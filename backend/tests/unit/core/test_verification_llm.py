"""Single-call LLM verifier: prompt, strict parser, pin (ADR-0040 §5)."""

import json
from uuid import UUID

import pytest

from evidencerag.core.verification_llm import (
    VERIFY_PROMPT_VERSION,
    VERIFY_RESPONSE_FORMAT,
    VerifyParseError,
    build_verify_prompt,
    parse_verify_response,
)
from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim

A, B, C = (ChunkId(UUID(int=i)) for i in (1, 2, 3))  # labelled c1, c2, c3
TEXTS = {A: "The Nile is 6,650 km long.", B: "Everest is 8,849 m high.", C: "Paris is in France."}
CLAIMS = [
    Claim(sentence_idx=0, text="The Nile is long.", cited=(A,), marker_count=1, start=0, end=20),
    Claim(sentence_idx=1, text="No source here.", cited=(), marker_count=0, start=21, end=40),
    Claim(sentence_idx=2, text="Everest is tall.", cited=(A, C), marker_count=2, start=41, end=60),
    Claim(sentence_idx=3, text="Mars is red.", cited=(B,), marker_count=1, start=61, end=70),
]
IDS = [A, B, C]


def reply(*entries: tuple[int, str, str | None]) -> str:
    return json.dumps({"verdicts": [{"id": i, "verdict": v, "evidence": e} for i, v, e in entries]})


VALID = reply((0, "supported", "c1"), (2, "misattributed", "c2"), (3, "unsupported", None))


def test_valid_reply_maps_to_verdicts() -> None:
    out = parse_verify_response(VALID, CLAIMS, IDS)
    assert [(v.sentence_idx, v.verdict, v.chunk_id) for v in out] == [
        (0, "supported", A),
        (2, "misattributed", B),  # c2 = B, not cited by sentence 2 (cites A, C)
        (3, "unsupported", None),
    ]
    assert (out[0].start, out[0].end) == (0, 20)


@pytest.mark.parametrize(
    "text",
    [
        reply((0, "supported", "c1"), (2, "misattributed", "c2")),  # missing id 3
        reply(  # extra id 1 (uncited sentence)
            (0, "supported", "c1"),
            (1, "unsupported", None),
            (2, "misattributed", "c2"),
            (3, "unsupported", None),
        ),
        reply((0, "supported", "c1"), (0, "supported", "c1"), (2, "misattributed", "c2")),
        reply((0, "maybe", "c1"), (2, "misattributed", "c2"), (3, "unsupported", None)),  # label
        reply((0, "uncited", None), (2, "misattributed", "c2"), (3, "unsupported", None)),
        reply((0, "supported", "c2"), (2, "misattributed", "c2"), (3, "unsupported", None)),
        reply((0, "supported", None), (2, "misattributed", "c2"), (3, "unsupported", None)),
        reply((0, "supported", "c9"), (2, "misattributed", "c2"), (3, "unsupported", None)),
        reply((0, "supported", "c1"), (2, "misattributed", "c1"), (3, "unsupported", None)),
        reply((0, "supported", "c1"), (2, "misattributed", "c2"), (3, "unsupported", "c1")),
        "```json\n" + VALID + "\n```",
        "not json at all",
        "",
        "[]",
        json.dumps({"verdicts": [], "note": "x"}),
        json.dumps({"verdicts": [{"id": 0, "verdict": "supported", "evidence": "c1", "x": 1}]}),
        json.dumps({"verdicts": [{"id": True, "verdict": "unsupported", "evidence": None}]}),
        json.dumps({"verdicts": "no"}),
    ],
)
def test_invalid_replies_are_rejected_whole(text: str) -> None:
    with pytest.raises(VerifyParseError):
        parse_verify_response(text, CLAIMS, IDS)


def test_prompt_lists_only_cited_sentences_and_chunk_labels() -> None:
    system, user = build_verify_prompt(CLAIMS, IDS, TEXTS)
    assert system.role == "system" and user.role == "user"
    assert "[c1] The Nile is 6,650 km long." in user.content
    assert "0: The Nile is long. (cites: c1)" in user.content
    assert "2: Everest is tall. (cites: c1, c3)" in user.content
    assert "No source here" not in user.content


def test_response_format_is_strict_json_schema() -> None:
    schema = VERIFY_RESPONSE_FORMAT["json_schema"]
    assert VERIFY_RESPONSE_FORMAT["type"] == "json_schema" and schema["strict"] is True
    item = schema["schema"]["properties"]["verdicts"]["items"]
    assert item["properties"]["verdict"]["enum"] == ["supported", "misattributed", "unsupported"]


# Bump VERIFY_PROMPT_VERSION whenever the prompt, schema or parser rules change, then update
# both values here. A prompt change without a bump fails this test.
PINNED = (1, "797bee66ea2deef5135a66fc15bdb8b29b226a1c56d390b8696a8d238837b8d5")


def test_prompt_hash_is_pinned_to_the_version() -> None:
    doc = {
        "messages": [
            {"role": m.role, "content": m.content} for m in build_verify_prompt(CLAIMS, IDS, TEXTS)
        ],
        "response_format": VERIFY_RESPONSE_FORMAT,
    }
    assert (VERIFY_PROMPT_VERSION, sha256_hex(canonical_json(doc))) == PINNED
