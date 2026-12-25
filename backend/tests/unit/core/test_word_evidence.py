"""Whether the files hold the words of a question (ADR-0065)."""

from uuid import UUID

import pytest

from evidencerag.core.lexical.bm25 import Bm25Index
from evidencerag.domain.ids import ChunkId

TEXT = "Script kiddies use ARP tools. ছুটির নিয়ম: সুন্দরবন ভ্রমণ। Rent 240."
INDEX = Bm25Index.build([(ChunkId(UUID(int=i)), TEXT) for i in range(40)], stopwords="none")


@pytest.mark.parametrize(
    "text",
    ["who are script kiddies", "what is ARP?", "ছুটির নিয়ম কী?", "সুন্দরবনের নিয়ম বলো", "ছুটি কত?"]
    + ["who are you", "", "what about 240", "?"],
)
def test_words_that_are_there_or_nothing_to_check(text: str) -> None:
    assert not INDEX.lacks_a_word_of(text)


@pytest.mark.parametrize(
    "text",
    ["tell me about Sheikh Hasina", "how do i cook biryani", "রাষ্ট্রপতি কে ছিলেন?"]
    + ["what is 15% of 240", "2+2", "script kiddies in France"],
)
def test_a_missing_word_or_arithmetic(text: str) -> None:
    assert INDEX.lacks_a_word_of(text)
