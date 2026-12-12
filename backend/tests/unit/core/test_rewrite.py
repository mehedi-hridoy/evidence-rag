"""Unit tests for the follow-up rewrite prompt and parser (ADR-015). Values hand-worked."""

import pytest

from evidencerag.core.rewrite import REWRITE_SYSTEM_PROMPT, build_rewrite_prompt, parse_rewrite
from evidencerag.domain.conversation import Turn


def test_prompt_is_system_plus_one_user_message_with_turns_then_followup() -> None:
    history = [
        Turn(role="user", text="What is a path parameter?"),
        Turn(role="assistant", text="A URL value."),
    ]
    msgs = build_rewrite_prompt(history, "and query ones?")
    assert [m.role for m in msgs] == ["system", "user"]
    assert msgs[0].content == REWRITE_SYSTEM_PROMPT
    assert msgs[1].content == (
        "Conversation:\nuser: What is a path parameter?\nassistant: A URL value.\n\n"
        "Follow-up question: and query ones?\n\nStandalone query:"
    )


def test_prompt_clips_long_turns() -> None:
    msgs = build_rewrite_prompt([Turn(role="user", text="x" * 2000)], "q")
    assert msgs[1].content.count("x") == 500


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("How do query parameters work?", "How do query parameters work?"),
        ('  "How do query parameters work?"  ', "How do query parameters work?"),
        ("Query: How do query parameters work?", "How do query parameters work?"),
        ('Standalone query: "How do query parameters work?"', "How do query parameters work?"),
        ("rewritten query:“how do query parameters work”", "how do query parameters work"),
        ("how   do\nquery parameters work", "how do query parameters work"),
    ],
)
def test_parse_cleans_output(raw: str, want: str) -> None:
    assert parse_rewrite(raw, "orig") == (want, False)


@pytest.mark.parametrize("raw", ["", "   ", '""', "Query:", "x" * 501, "line one\n\nline two"])
def test_parse_falls_back_to_the_original(raw: str) -> None:
    assert parse_rewrite(raw, "orig") == ("orig", True)


def test_parse_respects_max_chars() -> None:
    assert parse_rewrite("a" * 10, "orig", max_chars=10) == ("a" * 10, False)
    assert parse_rewrite("a" * 11, "orig", max_chars=10) == ("orig", True)
