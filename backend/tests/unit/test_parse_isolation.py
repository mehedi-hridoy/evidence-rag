"""PDFs are parsed in a worker process with a time and a memory limit (#222)."""

import time

import anyio
import pytest
from fakes import make_dense_pdf, make_pdf

from evidencerag.adapters.parsers import pdf
from evidencerag.domain.document import ParsedDocument, ParseRejected
from evidencerag.interfaces.parsers import build_parsers
from evidencerag.services import ingest
from evidencerag.services.errors import ParseFailed
from evidencerag.settings import Settings


def _greedy(data: bytes) -> ParsedDocument:
    bytearray(2 * 1024 * 1024 * 1024)  # twice the worker's ceiling
    raise AssertionError("the allocation should have failed")


def _stuck(data: bytes) -> ParsedDocument:
    time.sleep(30)
    raise AssertionError("the worker should have been killed")


def _parse(parser, data: bytes = b"%PDF-") -> ParsedDocument:  # type: ignore[no-untyped-def]
    return anyio.run(ingest._parse, "a.pdf", data, parser)


def test_the_event_loop_stays_responsive_while_a_pdf_is_parsed() -> None:
    data = make_dense_pdf(30)  # a few seconds of pure-Python parsing

    async def main() -> tuple[ParsedDocument, float]:
        worst = 0.0
        done = anyio.Event()

        async def probe() -> None:
            nonlocal worst
            while not done.is_set():
                started = time.perf_counter()
                # Round trips through a thread need the GIL, like serving a request does.
                for _ in range(20):
                    await anyio.to_thread.run_sync(lambda: None)
                worst = max(worst, time.perf_counter() - started)
                await anyio.sleep(0.05)

        async with anyio.create_task_group() as group:
            group.start_soon(probe)
            document = await ingest._parse("big.pdf", data, pdf.parse)
            done.set()
        return document, worst

    document, worst = anyio.run(main)
    assert len(document.sections) == 30
    # In a thread a probe takes about 0.4 s; with the parser in its own process, milliseconds.
    assert worst < 0.2


def test_parser_messages_cross_the_process_boundary() -> None:
    with pytest.raises(ParseFailed, match="scanned PDFs are not supported"):
        _parse(pdf.parse, make_pdf([None]))


def test_memory_hungry_file_is_refused() -> None:
    with pytest.raises(ParseFailed, match="too much memory"):
        _parse(_greedy)


def test_slow_file_is_refused_and_the_next_one_still_parses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ingest, "PARSE_TIMEOUT_S", 1.0)
    started = time.perf_counter()
    with pytest.raises(ParseFailed, match="more than 1 seconds"):
        _parse(_stuck)
    assert time.perf_counter() - started < 10
    monkeypatch.undo()
    assert _parse(pdf.parse, make_pdf(["still works"])).text == "still works"


@pytest.mark.parametrize("suffix", [".md", ".txt"])
def test_text_files_have_the_same_text_ceiling_as_pdfs(suffix: str) -> None:
    parse = build_parsers(Settings(max_pdf_chars=10))[suffix]
    assert parse("ক".encode() * 10).text == "ক" * 10  # 30 bytes, 10 characters
    with pytest.raises(ParseRejected, match="too large"):
        parse(b"x" * 11)
