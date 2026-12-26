"""Unit tests for events, claims, context and the budget rule. Expected values are hand-worked."""

from dataclasses import dataclass
from uuid import UUID

import pytest

from evidencerag.core.claims import (
    parse_citations,
    resolve,
    split_sentences,
    strip_markers,
    verification_sentences,
)
from evidencerag.core.context import (
    ContextOverflow,
    approx_tokens,
    fit_history,
    render_prompt,
    window_history,
)
from evidencerag.core.evaluation.retrieval_metrics import select_within_budget
from evidencerag.core.events import (
    EventLog,
    GenerationFailed,
    MessageCompleted,
    MessageDelta,
    VerificationCompleted,
    is_terminal,
)
from evidencerag.domain.conversation import Citation, Turn
from evidencerag.domain.ids import ChunkId, DocumentId
from evidencerag.domain.retrieval import ContextChunk

# --- EventLog ---


def test_event_log_seq_starts_at_one_and_since_slices() -> None:
    log = EventLog()
    assert log.last_seq == 0
    assert [log.append(MessageDelta(text=t)) for t in "abc"] == [1, 2, 3]
    assert [s for s, _ in log.since(0)] == [1, 2, 3]
    assert [s for s, _ in log.since(2)] == [3]
    assert log.since(3) == []
    assert [s for s, _ in log.since(-5)] == [1, 2, 3]
    log.close()
    assert log.closed
    with pytest.raises(RuntimeError):
        log.append(MessageDelta(text="d"))


def test_event_payloads_and_terminal_types() -> None:
    done = MessageCompleted(
        finish_reason="stop", input_tokens=8, output_tokens=None, cost_usd=None, text_length=3
    )
    assert done.payload() == {
        "finish_reason": "stop",
        "usage": {"input_tokens": 8, "output_tokens": None},
        "cost_usd": None,
        "text_length": 3,
    }
    assert not is_terminal(done)
    assert is_terminal(VerificationCompleted(sentences=()))
    assert is_terminal(GenerationFailed(code="x", message="m", retryable=False, partial_length=0))


# --- claims ---

TEXT = "Cats purr [c1]. Dogs bark [c2][c3]! Birds fly. [c4, c5]"
# "Cats purr [c1]." = 15 chars (0..15); one space; "Dogs bark [c2][c3]!" starts at 16 and is
# 10 + 4 + 4 + 1 = 19 chars (16..35); one space; "Birds fly." starts at 36 (10 chars, to 46),
# then " [c4, c5]" (1 + 8) belongs to it: 36..55 = len(TEXT).


def test_split_sentences_attaches_trailing_markers() -> None:
    assert len(TEXT) == 55
    assert split_sentences(TEXT) == [(0, 15), (16, 35), (36, 55)]


def test_split_sentences_edge_cases() -> None:
    assert split_sentences("") == []
    assert split_sentences("   \n ") == []
    assert split_sentences("3.5 is a number.") == [(0, 16)]  # no split inside 3.5
    assert split_sentences("One\nTwo") == [(0, 3), (4, 7)]  # newline ends a sentence
    assert split_sentences("Wait... what?! ok") == [(0, 7), (8, 14), (15, 17)]


def test_split_sentences_danda() -> None:
    text = "বাংলাদেশের রাজধানী ঢাকা। এটি একটি বড় শহর।"
    spans = split_sentences(text)
    assert [text[a:b] for a, b in spans] == ["বাংলাদেশের রাজধানী ঢাকা।", "এটি একটি বড় শহর।"]
    assert split_sentences("এক॥ দুই") == [(0, 3), (4, 7)]  # double danda
    assert split_sentences("এক।[c1] দুই") == [(0, 7), (8, 11)]  # marker attaches to its sentence
    assert split_sentences("এক।[c1][c2]\nদুই।") == [(0, 11), (12, 16)]
    assert split_sentences("৩।৫ ঠিক") == [(0, 7)]  # no whitespace after: no split


def test_parse_citations_forms_and_dedupe() -> None:
    refs = parse_citations(TEXT)
    assert [(r.sentence_idx, r.marker) for r in refs] == [
        (0, "c1"),
        (1, "c2"),
        (1, "c3"),
        (2, "c4"),
        (2, "c5"),
    ]
    assert (refs[0].sentence_start, refs[0].sentence_end) == (0, 15)
    dup = parse_citations("A [c1][c1] and [c1].")
    assert [(r.sentence_idx, r.marker) for r in dup] == [(0, "c1")]
    assert parse_citations("No markers here.") == []


def test_marker_before_or_after_punctuation() -> None:
    before = parse_citations("Cats purr [c1].")
    after = parse_citations("Cats purr. [c1]")
    assert [(r.sentence_idx, r.marker) for r in before] == [(0, "c1")]
    assert [(r.sentence_idx, r.marker) for r in after] == [(0, "c1")]


def test_strip_markers() -> None:
    assert strip_markers("Cats purr [c1]. Dogs [c2][c3] bark [c4, c5].") == "Cats purr. Dogs bark."
    assert strip_markers("plain") == "plain"


def _chunk(n: int) -> ContextChunk:
    return ContextChunk(
        marker=f"c{n}",
        chunk_id=ChunkId(UUID(int=n)),
        document_id=DocumentId(UUID(int=100 + n)),
        filename=f"f{n}.md",
        heading_path=(),
        start=n * 10,
        end=n * 10 + 5,
        token_count=n,
        rank=n,
        score=0.5,
        text="t",
    )


def test_resolve_maps_ordinal_to_chunk_and_out_of_range_to_none() -> None:
    chunks = [_chunk(1), _chunk(2)]
    refs = parse_citations("A [c1]. B [c2][c0][c99].")
    out = resolve(refs, chunks)
    assert [c.marker for c in out] == ["c1", "c2", "c0", "c99"]
    assert out[0].chunk_id == chunks[0].chunk_id and (out[0].start_char, out[0].end_char) == (
        10,
        15,
    )
    assert out[1].document_id == chunks[1].document_id
    assert out[2].chunk_id is None and out[3].chunk_id is None


def test_abstain_text_has_no_citations() -> None:
    assert parse_citations("I could not find this in your documents.") == []


def test_verification_sentences_shape() -> None:
    chunks = [_chunk(1)]
    cites = resolve(parse_citations("Cats purr [c1]. Plain."), chunks)
    sentences = verification_sentences("Cats purr [c1]. Plain.", cites)
    assert [(s["idx"], s["start"], s["end"], s["verdict"]) for s in sentences] == [
        (0, 0, 15, None),
        (1, 16, 22, None),
    ]
    assert sentences[0]["citations"][0]["chunk_id"] == str(UUID(int=1))
    assert sentences[1]["citations"] == []


# --- context ---


def test_approx_tokens_ascii_is_ceil_len_over_4() -> None:
    assert [approx_tokens("x" * n) for n in (0, 1, 4, 5, 8)] == [0, 1, 1, 2, 2]
    assert all(approx_tokens("a" * n) == -(-n // 4) for n in range(200))


def test_approx_tokens_bengali_chars_cost_about_half_a_token() -> None:
    assert approx_tokens("ক" * 100) == 51  # 100 * 0.51
    assert approx_tokens("ক" * 100 + "a" * 100) == 76  # 51 + 25


# Samples with their Qwen3.5-4B token counts, measured once (tokenizers 0.22.2,
# add_special_tokens=False) with tokenizer.json of Qwen/Qwen3.5-4B at revision
# 851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a; see the 2026-12-23 generator-tokens experiment doc.
_QWEN_SAMPLES = [
    (  # bn, 69 tokens
        "বাংলাদেশ দক্ষিণ এশিয়ার একটি সার্বভৌম রাষ্ট্র। দেশটির রাজধানী ঢাকা এবং এর সরকারি ভাষা বাংলা। "
        "পদ্মা, মেঘনা ও যমুনা নদী দেশের ভূগোলকে গড়ে তুলেছে।",
        69,
    ),
    (  # bn, 58 tokens (Bengali digits)
        "১৯৭১ সালের ২৬ মার্চ বাংলাদেশ স্বাধীনতার ঘোষণা দেয় এবং নয় মাসের মুক্তিযুদ্ধের পর "
        "১৬ ডিসেম্বর বিজয় অর্জন করে।",
        58,
    ),
    (  # bn, 58 tokens
        "ঢাকা বিশ্ববিদ্যালয় ১৯২১ সালে প্রতিষ্ঠিত হয়। এটি বাংলাদেশের প্রাচীনতম পাবলিক বিশ্ববিদ্যালয় "
        "এবং ভাষা আন্দোলনের কেন্দ্রস্থল ছিল।",
        58,
    ),
    (  # mixed, 66 tokens
        "FastAPI-তে পথ প্যারামিটার ঘোষণা করতে হলে ফাংশনের আর্গুমেন্টে টাইপ হিন্ট ব্যবহার করুন। "
        "এতে request স্বয়ংক্রিয়ভাবে যাচাই হয় এবং ডকুমেন্টেশনও তৈরি হয়।",
        66,
    ),
    (  # mixed, 53 tokens
        "নির্ভরতা ইনজেকশন (Dependency Injection) ব্যবহার করে আপনি Depends() দিয়ে শেয়ার্ড লজিক "
        "পুনরায় ব্যবহার করতে পারেন, যেমন ডাটাবেস সেশন বা current user।",
        53,
    ),
]


def test_approx_tokens_within_15_percent_of_qwen_counts() -> None:
    for text, qwen in _QWEN_SAMPLES:
        assert abs(approx_tokens(text) - qwen) / qwen <= 0.15, text


def test_old_chars_over_4_underestimates_bangla_by_about_half() -> None:
    text, qwen = _QWEN_SAMPLES[0]
    assert -(-len(text) // 4) < 0.6 * qwen < approx_tokens(text)


def test_fit_history_trims_oldest_turns_and_keeps_evidence() -> None:
    chunks = [_chunk(1)]
    turns = _turns("q" * 400, "a" * 400, "q" * 40, "a" * 40)
    full = fit_history(turns, chunks, "why?", num_ctx=100_000)
    assert full == turns
    # system prompt + evidence + question ~ base; room for only the two short turns
    base = sum(approx_tokens(m.content) for m in render_prompt([], chunks, "why?"))
    fitted = fit_history(turns, chunks, "why?", num_ctx=base + 40, reserve=0)
    assert [t.text for t in fitted] == ["q" * 40, "a" * 40]
    assert "[c1]" in render_prompt(fitted, chunks, "why?")[-1].content


def test_fit_history_counts_bangla_at_the_script_rate() -> None:
    chunks = [_chunk(1)]
    bn, en = "ক" * 400, "a" * 400  # 196 vs 100 tokens
    base = sum(approx_tokens(m.content) for m in render_prompt([], chunks, "why?"))
    limit = base + 150
    assert fit_history(_turns(en), chunks, "why?", num_ctx=limit, reserve=0) != []
    assert fit_history(_turns(bn), chunks, "why?", num_ctx=limit, reserve=0) == []


def test_fit_history_raises_when_evidence_alone_overflows() -> None:
    with pytest.raises(ContextOverflow):
        fit_history(_turns("hi"), [_chunk(1)], "why?", num_ctx=10, reserve=0)


def _turns(*texts: str) -> list[Turn]:
    return [Turn(role="user" if i % 2 == 0 else "assistant", text=t) for i, t in enumerate(texts)]


def test_window_history_by_turn_count() -> None:
    turns = _turns("a", "b", "c", "d")
    kept, dropped = window_history(turns, max_turns=3, max_tokens=100, count=len)
    assert [t.text for t in kept] == ["b", "c", "d"] and dropped == 1


def test_window_history_by_tokens_stops_at_first_misfit() -> None:
    turns = _turns("x" * 5, "y" * 20, "z" * 5)
    # newest first: z (5) fits; y (20) would make 25 > 10 -> stop; x is not kept across the gap.
    kept, dropped = window_history(turns, max_turns=10, max_tokens=10, count=len)
    assert [t.text for t in kept] == ["z" * 5] and dropped == 2
    assert window_history([], max_turns=3, max_tokens=3, count=len) == ([], 0)


def test_render_prompt_shape() -> None:
    chunks = [_chunk(1), _chunk(2)]
    messages = render_prompt(_turns("hi", "yo"), chunks, "Why?")
    assert [m.role for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[-1].content == "Context:\n\n[c1] t\n\n[c2] t\n\nQuestion: Why?"


# --- budget rule ---


@dataclass
class _C:
    token_count: int


def test_select_within_budget_prefix_stops_at_first_misfit() -> None:
    chunks = [_C(3), _C(4), _C(5), _C(1)]
    assert (
        select_within_budget(chunks, 7) == chunks[:2]
    )  # 3+4=7 fits; +5 does not; 1 not skipped to
    assert select_within_budget(chunks, 2) == []
    assert select_within_budget(chunks, 100) == chunks
    with pytest.raises(ValueError):
        select_within_budget(chunks, -1)


def test_verification_sentences_carry_verdicts() -> None:
    chunks = [_chunk(1)]
    cites = resolve(parse_citations("Cats purr [c1]. Plain."), chunks)
    rows = [
        {"sentence_idx": 0, "verdict": "supported", "chunk_id": str(UUID(int=1))},
        {"sentence_idx": 1, "verdict": "uncited", "chunk_id": None},
    ]
    s = verification_sentences("Cats purr [c1]. Plain.", cites, rows)
    assert [(x["sentence_idx"], x["verdict"], x["chunk_id"]) for x in s] == [
        (0, "supported", str(UUID(int=1))),
        (1, "uncited", None),
    ]


def test_system_prompt_names_only_the_english_phrase_for_english() -> None:
    from evidencerag.core.context import system_prompt
    from evidencerag.domain.answer import ABSTAIN_PHRASES

    p = system_prompt("What do cats eat?")
    assert "language of the question" in p
    assert ABSTAIN_PHRASES["en"] in p
    assert ABSTAIN_PHRASES["bn"] not in p


def test_system_prompt_names_only_the_bangla_phrase_for_bangla() -> None:
    from evidencerag.core.context import system_prompt
    from evidencerag.domain.answer import ABSTAIN_PHRASES

    p = system_prompt("বিড়াল কী খায়?")
    assert ABSTAIN_PHRASES["bn"] in p
    assert ABSTAIN_PHRASES["en"] not in p


def test_system_prompt_falls_back_to_english_for_mixed_or_no_letters() -> None:
    from evidencerag.core.context import system_prompt
    from evidencerag.domain.answer import ABSTAIN_PHRASES

    for q in ("12345 ?!", "", "cats কী খায় what do they eat today"):
        p = system_prompt(q)
        assert ABSTAIN_PHRASES["en"] in p, q
        assert ABSTAIN_PHRASES["bn"] not in p, q


def test_render_prompt_is_deterministic_and_uses_question_language() -> None:
    from evidencerag.core.context import render_prompt, system_prompt

    a = render_prompt([], [_chunk(1)], "What do cats eat?")
    assert a == render_prompt([], [_chunk(1)], "What do cats eat?")
    assert a[0].content == system_prompt("What do cats eat?")


def test_abstain_phrase_follows_question_language() -> None:
    from evidencerag.core.context import abstain_phrase
    from evidencerag.domain.answer import ABSTAIN_PHRASES

    assert abstain_phrase("বিড়াল কী খায়?") == ABSTAIN_PHRASES["bn"]
    assert abstain_phrase("What do cats eat?") == ABSTAIN_PHRASES["en"]


# the live answer of #224: "…surrender." is 90 chars, then " [c1]" and three times ", [cN]"
COMMA_CLAIM = (
    "The Bangladesh Liberation War ended on 16 December 1971, following the Pakistani surrender."
)
COMMA_ANSWER = COMMA_CLAIM + " [c1], [c3], [c5], [c6]"


def test_comma_separated_groups_belong_to_the_sentence() -> None:
    assert split_sentences(COMMA_ANSWER) == [(0, len(COMMA_ANSWER))]
    assert strip_markers(COMMA_ANSWER) == COMMA_CLAIM
    assert [r.marker for r in parse_citations(COMMA_ANSWER)] == ["c1", "c3", "c5", "c6"]
    two = COMMA_ANSWER + " It lasted nine months [c2]."
    end = len(COMMA_ANSWER)
    assert split_sentences(two) == [(0, end), (end + 1, len(two))]
    assert [(r.sentence_idx, r.marker) for r in parse_citations(two)][-1] == (1, "c2")
    assert split_sentences("এক। [c1]; [c2] দুই।") == [(0, 14), (15, 19)]


def test_commas_in_prose_are_kept() -> None:
    assert strip_markers("Cats purr [c1], and dogs bark [c2].") == "Cats purr, and dogs bark."
    assert strip_markers("A [c1], B [c2], C.") == "A, B, C."
    assert strip_markers("Purr [c1], [c2], then sleep [c3],[c4].") == "Purr, then sleep."


def test_stored_rows_of_an_old_comma_answer_follow_their_offsets() -> None:
    # old rules: "A. [c1], [c2] B [c3]." was one sentence, 0..21, and "C." was index 1.
    # New sentences: "A. [c1], [c2]" 0..13, "B [c3]." 14..21, "C." 22..24.
    text = "A. [c1], [c2] B [c3]. C."
    rows = [
        Citation(
            sentence_idx=0, sentence_start=0, sentence_end=21, marker="c1", verdict="supported"
        ),
        Citation(sentence_idx=1, sentence_start=22, sentence_end=24, marker="", verdict="uncited"),
    ]
    s = verification_sentences(text, rows)
    assert [(x["start"], x["verdict"]) for x in s] == [
        (0, "supported"),
        (14, None),
        (22, "uncited"),
    ]
    assert [c["marker"] for c in s[0]["citations"]] == ["c1"] and s[2]["citations"] == []
