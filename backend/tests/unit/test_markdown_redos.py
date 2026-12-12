import time

import pytest

from evidencerag.adapters.parsers.markdown import PARSER_VERSION, parse


@pytest.mark.parametrize(
    "doc",
    [
        "# a" + " " * 20_000 + "b\n",
        "# a" + "\t" * 20_000 + "b\n",
        "# a" + " " * 20_000 + "b {\n",
        "# a" + " {" * 10_000 + "\n",
        "# a " + " " * 20_000 + "#" * 5 + "x\n",
    ],
)
def test_heading_parse_is_fast_on_long_whitespace_runs(doc: str) -> None:
    started = time.perf_counter()
    parse(doc.encode())
    assert time.perf_counter() - started < 0.5


def test_two_mib_adversarial_document_parses_quickly() -> None:
    doc = ("# a" + " " * 4000 + "b {\n") * 500
    data = doc.encode()[: 2 * 1024 * 1024]
    started = time.perf_counter()
    parse(data)
    assert time.perf_counter() - started < 3


def test_heading_cleaning_parity() -> None:
    assert parse(b"# Title ##\n").sections[0].heading_path == ("Title",)
    assert parse(b"## Title {#slug}\n").sections[0].heading_path == ("Title",)
    assert parse(b"# C#\n").sections[0].heading_path == ("C#",)
    assert PARSER_VERSION == "md-0.1.0"


def test_strip_markers_is_fast_on_space_runs() -> None:
    from evidencerag.core.claims import strip_markers

    started = time.perf_counter()
    assert strip_markers("a" + " " * 50_000 + "b [c1]") == "a" + " " * 50_000 + "b"
    assert time.perf_counter() - started < 0.5
