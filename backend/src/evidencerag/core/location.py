"""Where in a document a passage is, in words a reader can use to find it."""

import re
from collections.abc import Sequence

_PAGE = re.compile(r"Page (\d+)")


def describe_location(paths: Sequence[Sequence[str]]) -> str | None:
    """``paths``: the heading paths of the sections a passage touches, in order. A PDF's end in
    ``Page N`` (``adapters/parsers/pdf.py``). Examples: ``Viruses, pages 5-6``, ``Rent to Bills``.
    None when the document has neither pages nor headings."""
    found = [p for p in paths if p]
    if not found:
        return None
    first, last = found[0], found[-1]
    a, b = _PAGE.fullmatch(first[-1]), _PAGE.fullmatch(last[-1])
    if a is None or b is None:
        return first[-1] if first[-1] == last[-1] else f"{first[-1]} to {last[-1]}"
    start = ", ".join((*first[:-1], f"page {a[1]}"))
    if first == last:
        return start
    if first[:-1] == last[:-1]:
        return ", ".join((*first[:-1], f"pages {a[1]}-{b[1]}"))
    return start + " to " + ", ".join((*last[:-1], f"page {b[1]}"))
