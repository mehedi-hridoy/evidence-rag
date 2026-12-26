"""How much to read: one mention or a whole section (ADR-0070)."""

from uuid import UUID

from evidencerag.core.retrieval.scope import Passage, choose
from evidencerag.domain.ids import ChunkId, DocumentId

DOC, OTHER = DocumentId(UUID(int=1)), DocumentId(UUID(int=2))


def cid(n: int) -> ChunkId:
    return ChunkId(UUID(int=100 + n))


def book(*chapters: tuple[str, int], pages: bool = True) -> list[Passage]:
    out: list[Passage] = []
    for title, size in chapters:
        for _ in range(size):
            path = (title, f"Page {len(out) + 1}") if pages else (title,)
            out.append(Passage(id=cid(len(out)), document=DOC, tokens=100, path=path))
    return out


def picked(result: list) -> dict[int, str]:  # type: ignore[type-arg]
    return {c.id.int - 100: c.reason for c in result}


def test_without_evidence_for_more_it_is_the_ranking() -> None:
    got = choose("what is due?", book(("A", 9), ("B", 9)), [cid(0), cid(9), cid(5)], [], budget=250)
    assert picked(got) == {0: "meaning", 9: "meaning"}


def test_a_rare_word_brings_its_passage_in() -> None:
    ranking = [cid(n) for n in range(10)]
    got = choose("the caretaker?", book(("A", 20)), ranking, [(cid(17),)], budget=400)
    assert picked(got)[17] == "word"
    assert picked(got)[0] == "meaning"


def test_a_rare_word_is_read_with_little_room_too() -> None:
    passages = [Passage(id=cid(n), document=DOC, tokens=256, path=()) for n in range(20)]
    got = choose("caretaker?", passages, [cid(0), cid(1)], [(cid(17), cid(18))], budget=1000)
    assert picked(got) == {0: "meaning", 17: "word", 1: "meaning"}


def test_rare_words_never_go_over_the_budget() -> None:
    sizes = [450, 240, 240, 240, 240]
    passages = [Passage(id=cid(n), document=DOC, tokens=t, path=()) for n, t in enumerate(sizes)]
    got = choose("x", passages, [cid(0)], [(cid(1), cid(2), cid(3))], budget=1000)
    assert sum(sizes[n] for n in picked(got)) <= 1000
    assert picked(choose("x", passages, [cid(0)], [(cid(1),)], budget=600)) == {0: "meaning"}


def test_a_named_chapter_is_read_as_a_whole_and_leaves_room() -> None:
    passages = book(("Locks", 10), ("Chapter 2: Trojans", 5), ("Keys", 10))
    got = picked(
        choose("tell me about trojans", passages, [cid(0), cid(12), cid(3)], [], budget=800)
    )
    assert {n for n, why in got.items() if why == "section"} == {10, 11, 12, 13, 14}
    assert 3 in got


def test_a_section_most_of_which_matches_is_the_topic() -> None:
    passages = book(("Locks", 10), ("Malware", 5), ("Keys", 10))
    ranking = [cid(n) for n in (11, 13, 14, 2, 20)]
    got = picked(choose("programs that harm", passages, ranking, [], budget=1000))
    assert got[10] == got[12] == "section"


def test_a_title_in_the_plural_is_asked_for_in_the_singular() -> None:
    passages = book(("Keys", 30), ("Chapter 2: Trojans", 6), ("Worms", 30))
    got = picked(choose("what is a trojan?", passages, [cid(30)], [], budget=2000))
    assert set(got) == set(range(30, 36))
    passages = book(("Keys", 30), ("Cookies", 6), ("HTTPS", 30))
    got = picked(choose("what is a cookie?", passages, [cid(30)], [], budget=2000))
    assert set(got) == set(range(30, 36))
    got = picked(choose("http codes", passages, [cid(0)], [], budget=2000))
    assert "section" not in got.values()


def test_in_a_small_file_most_passages_match_and_that_means_nothing() -> None:
    passages = book(("Locks", 4), ("Gardens", 4), ("Bridges", 4))
    ranking = [cid(n) for n in (5, 0, 6, 1, 2, 3, 4, 7, 8, 9, 10, 11)]
    got = picked(choose("sun for tomatoes", passages, ranking, [], budget=2000))
    assert "section" not in got.values()


def test_a_big_chapter_is_cut_to_its_best_passages() -> None:
    passages = book(("Trojans", 40), ("Keys", 10))
    got = picked(choose("trojans", passages, [cid(30), cid(31), cid(45)], [], budget=1000))
    assert {30, 31} <= set(got) and len(got) <= 10
    assert 45 in got


def test_a_small_gap_is_read_but_not_across_documents() -> None:
    passages = book(("", 0), pages=False) + [
        Passage(id=cid(n), document=DOC if n < 5 else OTHER, tokens=100, path=()) for n in range(10)
    ]
    assert picked(choose("x", passages, [cid(1), cid(3)], [], budget=900)) == {
        1: "meaning", 3: "meaning", 2: "between",
    }  # fmt: skip
    assert set(picked(choose("x", passages, [cid(4), cid(6)], [], budget=900))) == {4, 6}


def test_nothing_found_nothing_read() -> None:
    assert choose("x", book(("A", 3)), [], [], budget=900) == []


def test_a_title_that_is_a_number_can_be_named() -> None:
    passages = book(("0.46.0", 6), ("0.47.0", 6), pages=False)
    got = picked(choose("what changed in 0.47.0", passages, [cid(1), cid(7)], [], budget=1200))
    assert {n for n, why in got.items() if why == "section"} >= {6, 8, 9, 10, 11}
