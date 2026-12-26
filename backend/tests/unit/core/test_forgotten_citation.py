"""A last sentence without a citation gets the passage that holds it word for word (ADR-0073)."""

from uuid import UUID

from evidencerag.core.claims import forgotten_citation
from evidencerag.domain.ids import ChunkId, DocumentId
from evidencerag.domain.retrieval import ContextChunk


def passages(*texts: str) -> list[ContextChunk]:
    return [
        ContextChunk(
            marker=f"c{n}",
            chunk_id=ChunkId(UUID(int=n)),
            document_id=DocumentId(UUID(int=99)),
            filename="a.md",
            heading_path=(),
            start=0,
            end=len(t),
            token_count=9,
            rank=n,
            score=0.0,
            text=t,
        )
        for n, t in enumerate(texts, 1)
    ]


READ = passages(
    "Locks have pins.",
    "The lighthouse keeper was\ncalled Wrenfield. It rained.",
    "বাউল গান লোকসংগীতের ধারা।",
)


def test_the_passage_with_these_words_is_cited() -> None:
    assert forgotten_citation("The lighthouse keeper was called Wrenfield.", READ) == "c2"
    assert forgotten_citation("বাউল গান লোকসংগীতের ধারা।", READ) == "c3"


def test_only_the_last_sentence_counts() -> None:
    text = "Locks have pins [c1]. The lighthouse keeper was called Wrenfield."
    assert forgotten_citation(text, READ) == "c2"


def test_the_same_words_with_another_meaning_are_not_enough() -> None:
    read = passages("Members may not borrow rare atlases.", "Room 12 opens at 9 and room 9 at 12.")
    assert forgotten_citation("Members may borrow rare atlases.", read) is None
    assert forgotten_citation("Room 9 opens at 12 and room 12 at 9.", read) is None


def test_no_marker_where_it_would_stand_alone_or_break_a_table() -> None:
    assert forgotten_citation("The lighthouse keeper was called Wrenfield.\n", READ) is None
    assert forgotten_citation("| The lighthouse keeper | was called Wrenfield |", READ) is None


def test_nothing_is_guessed() -> None:
    assert forgotten_citation("The lighthouse keeper was not called Wrenfield.", READ) is None
    assert forgotten_citation("The lighthouse keeper was called Wrenfield [c2].", READ) is None
    assert forgotten_citation("It rained.", READ) is None  # too few words to tell
    assert forgotten_citation("", READ) is None
