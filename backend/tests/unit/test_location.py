import pytest

from evidencerag.core.location import describe_location


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        ([], None),
        ([()], None),
        ([("Page 5",)], "page 5"),
        ([("Page 5",), ("Page 6",), ("Page 7",)], "pages 5-7"),
        ([("Viruses", "Page 5")], "Viruses, page 5"),
        ([("Viruses", "Page 5"), ("Viruses", "Page 6")], "Viruses, pages 5-6"),
        ([("Viruses", "Page 5"), ("Worms", "Page 6")], "Viruses, page 5 to Worms, page 6"),
        ([("Page 1",), ("Viruses", "Page 2")], "page 1 to Viruses, page 2"),
        ([("Agreement", "Rent")], "Rent"),
        ([(), ("Agreement", "Rent"), ("Agreement", "Bills")], "Rent to Bills"),
        ([("Loans", "Overview"), ("Cards", "Overview")], "Overview"),
        ([("ভাড়া",)], "ভাড়া"),
    ],
)
def test_location(paths: list[tuple[str, ...]], expected: str | None) -> None:
    assert describe_location(paths) == expected
