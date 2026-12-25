"""Messages that are not about the documents (ADR-0065)."""

import pytest

from evidencerag.core.general import (
    MAX_TITLES,
    build_general_prompt,
    build_route_prompt,
    is_bare_topic,
    is_general,
)
from evidencerag.domain.conversation import Turn


@pytest.mark.parametrize(
    "output", ["GENERAL", " general.\n", '"General"', "**GENERAL**", "GENERAL.\nThe message is"]
)
def test_a_plain_general_is_general(output: str) -> None:
    assert is_general(output)


@pytest.mark.parametrize("output", ["FILES", "", "I think GENERAL", "GENERAL or FILES", "FILES."])
def test_anything_else_searches_the_files(output: str) -> None:
    assert not is_general(output)


def test_the_router_sees_titles_not_file_names() -> None:
    names = ["Gray_Hat_Python.pdf", *[f"{i}.md" for i in range(50)]]
    asked = build_route_prompt("what is a debugger", names)[-1].content
    assert asked.startswith("File titles: Gray Hat Python; 0; 1;")
    assert asked.count(";") == MAX_TITLES - 1
    assert asked.endswith("Message: what is a debugger")


def test_the_general_prompt_keeps_the_conversation() -> None:
    turns = [Turn(role="user", text="who is Ada?"), Turn(role="assistant", text="A mathematician.")]
    messages = build_general_prompt("when was she born", turns)
    assert [m.role for m in messages] == ["system", "user", "assistant", "user"]
    assert "Bangla script" not in messages[0].content
    assert "Bangla script" in build_general_prompt("tumi ki korte paro bolo", [])[0].content


@pytest.mark.parametrize(
    "text",
    ["sheikh hasina", "photosynthesis", "শেখ হাসিনা", "large language models"],
)
def test_a_name_or_topic_alone_is_bare(text: str) -> None:
    assert is_bare_topic(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "can I keep a dog in the flat?",
        "who founded it",
        "pets allowed?",
        "কুকুর রাখা যাবে?",
        "my salary",
        "explain photosynthesis",
        "শেখ হাসিনা কে",
        "rent 2024",
        "red green blue black white",
    ],
)
def test_questions_and_requests_are_not_bare(text: str) -> None:
    assert not is_bare_topic(text)


def test_only_a_bare_topic_adds_the_hint() -> None:
    plain = build_route_prompt("sheikh hasina", ["lease.pdf"])
    hinted = build_route_prompt("sheikh hasina", ["lease.pdf"], bare=True)
    assert hinted[0].content.startswith(plain[0].content)
    assert "well-known" in hinted[0].content[len(plain[0].content) :]
    assert hinted[1] == plain[1]
