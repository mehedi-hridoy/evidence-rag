from evidencerag.domain.answer import ABSTAIN_PHRASES, could_be_abstention, is_looping


def test_could_be_abstention() -> None:
    for phrase in ABSTAIN_PHRASES.values():
        assert all(could_be_abstention(phrase[:n]) for n in range(len(phrase) + 1))
        assert not could_be_abstention(phrase + " But")
        marked = phrase + " [c1]"
        assert all(could_be_abstention(marked[:n]) for n in range(len(marked) + 1))
        assert could_be_abstention("[c1] " + phrase)
    assert not could_be_abstention("I think")


def test_is_looping() -> None:
    assert is_looping("He left in " + "e 2003-er January " * 5)
    assert not is_looping("He left in " + "e 2003-er January " * 3)
    assert not is_looping("| a | b |\n" + "|---" * 30 + "-" * 200)
    assert not is_looping("- Lock one\n- Lock two\n- Lock three\n- Lock four\n- Lock five\n")
    assert not is_looping("")
    assert not is_looping("nop sled: " + r"\x90" * 60)
    assert not is_looping("A" * 300)
    assert not is_looping("0x90 " * 60)
