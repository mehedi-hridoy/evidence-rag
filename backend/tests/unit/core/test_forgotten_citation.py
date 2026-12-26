"""A last sentence without a citation gets the passage that holds all its words (ADR-0073)."""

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


def test_the_passage_with_every_word_is_cited() -> None:
    assert forgotten_citation("The lighthouse keeper was called Wrenfield.", READ) == "c2"
    assert forgotten_citation("বাউল গান লোকসংগীতের ধারা।", READ) == "c3"


def test_only_the_last_sentence_counts() -> None:
    text = "Locks have pins [c1]. The keeper was called Wrenfield."
    assert forgotten_citation(text, READ) == "c2"


def test_nothing_is_guessed() -> None:
    assert forgotten_citation("The lighthouse keeper was not called Wrenfield.", READ) is None
    assert forgotten_citation("The lighthouse keeper was called Wrenfield [c2].", READ) is None
    assert forgotten_citation("It rained.", READ) is None  # too few words to tell
    assert forgotten_citation("", READ) is None
