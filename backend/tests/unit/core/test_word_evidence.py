"""Whether the files hold the words of a question (ADR-0065)."""

from uuid import UUID

import pytest

from evidencerag.core.lexical.bm25 import Bm25Index, singular
from evidencerag.domain.ids import ChunkId

TEXT = "Script kiddies use ARP tools. ছুটির নিয়ম: সুন্দরবন ভ্রমণ। Rent 240."
INDEX = Bm25Index.build([(ChunkId(UUID(int=i)), TEXT) for i in range(40)], stopwords="none")


@pytest.mark.parametrize(
    "text",
    ["who are script kiddies", "what is ARP?", "ছুটির নিয়ম কী?", "সুন্দরবনের নিয়ম বলো", "ছুটি কত?"]
    + ["who are you", "", "what about 240", "?", "script kiddies in France"],
)
def test_words_that_are_there_or_nothing_to_check(text: str) -> None:
    assert not INDEX.mostly_lacks(text)


@pytest.mark.parametrize(
    "text",
    ["tell me about Sheikh Hasina", "how do i cook biryani", "রাষ্ট্রপতি কে ছিলেন?"]
    + ["what is 15% of 240", "2+2"],
)
def test_a_missing_word_or_arithmetic(text: str) -> None:
    assert INDEX.mostly_lacks(text)


def test_the_passages_of_a_rare_word() -> None:
    docs = [(ChunkId(UUID(int=i)), "rent is due") for i in range(9)]
    docs[4] = (docs[4][0], "the caretaker keeps the rent, সুন্দরবন")
    index = Bm25Index.build(docs, stopwords="none")
    assert index.rare_words("who is the caretaker?") == [(docs[4][0],)]
    assert index.rare_words("সুন্দরবনের কথা বলো") == [(docs[4][0],)]
    assert index.rare_words("how much is the rent and the pool") == []


def test_singular_and_plural_are_one_word() -> None:
    docs = [(ChunkId(UUID(int=i)), "rent is due") for i in range(600)]
    docs[4] = (docs[4][0], "tigers hunt the mugger crocodile; two bodies, one box")
    index = Bm25Index.build(docs, stopwords="none")
    for question in ("tell me about crocodiles", "a tiger", "the body?", "boxes"):
        assert index.rare_words(question) == [(docs[4][0],)], question
        assert not index.mostly_lacks(question), question  # one mention among 600 counts
    assert index.mostly_lacks("tell me about elephants")


@pytest.mark.parametrize(
    ("word", "one"),
    [("crocodiles", "crocodile"), ("cities", "city"), ("boxes", "box"), ("classes", "class")]
    + [("glass", "glass"), ("virus", "virus"), ("analysis", "analysis"), ("gas", "gas")],
)
def test_singular(word: str, one: str) -> None:
    assert singular(word) == one


def test_a_rare_word_stays_rare_when_its_plural_is_common() -> None:
    docs = [(ChunkId(UUID(int=i)), "the guards") for i in range(9)]
    docs[4] = (docs[4][0], "one guard")
    index = Bm25Index.build(docs, stopwords="none")
    assert index.rare_words("the guard?") == [(docs[4][0],)]
