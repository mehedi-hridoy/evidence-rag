"""Fixed replies about using the app (ADR-0065)."""

import pytest

from evidencerag.core.app_help import match_app_help


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("so do i need document", "you need no file"),
        ("Do I need to upload a file first?", "you need no file"),
        ("is a document required?", "you need no file"),
        ("can i upload an excel file here", "Save a Word or Excel file"),
        ("what kind of files can I upload?", "PDF, Markdown"),
        ("which file types do you support", "PDF, Markdown"),
        ("why are you so slow??", "slow part"),
    ],
)
def test_questions_about_the_app(text: str, says: str) -> None:
    assert says in (match_app_help(text) or "")


@pytest.mark.parametrize(
    "text",
    [
        "do i need a document to travel to India",
        "what files does the installer create",
        "why is the query so slow",
        "can i add a photo to my passport application",
        "do i need a licence",
        "",
    ],
)
def test_questions_about_a_subject_are_left_alone(text: str) -> None:
    assert match_app_help(text) is None
