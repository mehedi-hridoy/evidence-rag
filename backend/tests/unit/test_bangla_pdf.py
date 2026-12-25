"""Bangla PDFs are read with Poppler's pdftotext (ADR-0054). Needs poppler-utils installed."""

import io
import os
import time
from pathlib import Path

import anyio
import pytest
from pypdf import PdfReader, PdfWriter

from evidencerag.adapters.parsers import pdf
from evidencerag.adapters.parsers.common import nfc
from evidencerag.domain.document import ParsedDocument, ParseRejected
from evidencerag.services import ingest
from evidencerag.services.errors import ParseFailed
from evidencerag.services.parse_queue import ParseQueue

FIXTURES = Path(__file__).parent.parent / "fixtures"
BANGLA = (FIXTURES / "bn.pdf").read_bytes()
ENGLISH = (FIXTURES / "en.pdf").read_bytes()
EXPECTED = nfc("ছুটির নিয়ম\nপ্রত্যেক কর্মী বছরে ২২ দিন বার্ষিক ছুটি পাবেন। অসুস্থতার ছুটি ১৪ দিন।")


def _fake_tool(tmp_path: Path, script: str) -> str:
    tool = tmp_path / "pdftotext"
    tool.write_text(f"#!/bin/sh\n{script}\n")
    tool.chmod(0o700)
    return str(tool)


def test_bangla_text_is_exact() -> None:
    doc = pdf.parse(BANGLA)
    assert doc.text == EXPECTED
    assert [(s.heading_path, s.start, s.end) for s in doc.sections] == [
        (("Page 1",), 0, len(EXPECTED))
    ]


def test_bangla_text_is_exact_through_the_memory_capped_worker() -> None:
    doc = anyio.run(ingest._parse, "bn.pdf", BANGLA, pdf.parse, ParseQueue())
    assert doc.text == EXPECTED


def test_english_output_is_unchanged_and_does_not_need_the_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pdf, "_PDFTOTEXT", "/nonexistent/pdftotext")
    assert pdf.parse(ENGLISH).text == (
        "Travel policy\n"
        "Employees may claim hotel costs up to 4500 taka per night. "
        "Claims must be filed within 14 days of return.\n"
        "Approval\nGrade Approver\nOfficer Department head\nManager Managing director"
    )


def test_page_numbers_survive_a_blank_page() -> None:
    writer = PdfWriter()
    page = PdfReader(io.BytesIO(BANGLA)).pages[0]
    writer.add_page(page)
    writer.add_blank_page(width=200, height=200)
    writer.add_page(page)
    buf = io.BytesIO()
    writer.write(buf)

    doc = pdf.parse(buf.getvalue())

    assert doc.text == f"{EXPECTED}\n\n{EXPECTED}"
    assert [s.heading_path for s in doc.sections] == [("Page 1",), ("Page 3",)]
    assert doc.text[doc.sections[1].start : doc.sections[1].end] == EXPECTED


def test_only_bangla_pages_take_the_tools_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(ENGLISH)))
    writer.append(PdfReader(io.BytesIO(BANGLA)))
    buf = io.BytesIO()
    writer.write(buf)
    english = pdf.parse(ENGLISH)

    doc = pdf.parse(buf.getvalue())
    assert doc.text == f"{english.text}\n\n{EXPECTED}"
    assert [s.heading_path for s in doc.sections] == [("Page 1",), ("Page 2",)]

    fake = _fake_tool(tmp_path, "printf 'other\\fবাংলা\\f'")
    monkeypatch.setattr(pdf, "_PDFTOTEXT", fake)
    assert pdf.parse(buf.getvalue()).text == f"{english.text}\n\nবাংলা"


def test_the_tool_does_not_see_the_servers_secrets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("EVIDENCERAG_DATABASE_URL", "postgresql://u:secret@db/x")
    monkeypatch.setattr(pdf, "_PDFTOTEXT", _fake_tool(tmp_path, "exec env"))
    env = pdf._pdftotext(b"", 10_000).decode()
    assert "LC_ALL=C.UTF-8" in env
    assert "secret" not in env and "EVIDENCERAG" not in env


def _with_missing_tool(data: bytes) -> ParsedDocument:
    """Runs in the worker, which is reused, so the module is put back."""
    original, pdf._PDFTOTEXT = pdf._PDFTOTEXT, "/nonexistent/pdftotext"
    try:
        return pdf.parse(data)
    finally:
        pdf._PDFTOTEXT = original


def test_the_reason_for_a_failure_is_logged_by_the_server(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with pytest.raises(ParseFailed, match="Bangla text extractor is missing or failed"):
        anyio.run(ingest._parse, "a.pdf", BANGLA, _with_missing_tool, ParseQueue())
    assert "could not run: FileNotFoundError" in caplog.text
    assert "ছ" not in caplog.text


@pytest.mark.parametrize(
    ("script", "reason"),
    [("exit 3", "exit code 3"), ("exec sleep 30", "timed out after 0.5 s")],
)
def test_the_failure_reason_is_recorded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, script: str, reason: str
) -> None:
    monkeypatch.setattr(pdf, "_PDFTOTEXT", _fake_tool(tmp_path, script))
    monkeypatch.setattr(pdf, "_POPPLER_TIMEOUT_S", 0.5)
    with pytest.raises(pdf.ExtractorFailed) as caught:
        pdf.parse(BANGLA)
    assert caught.value.reason == reason


@pytest.mark.parametrize(
    "script",
    [
        None,  # not installed
        "exit 1",
        "printf 'no page break'",
        "printf 'no Bangla\\f'",
    ],
)
def test_a_missing_or_failing_tool_rejects_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, script: str | None
) -> None:
    tool = "/nonexistent/pdftotext" if script is None else _fake_tool(tmp_path, script)
    monkeypatch.setattr(pdf, "_PDFTOTEXT", tool)
    with pytest.raises(ParseRejected, match="Bangla text extractor is missing or failed"):
        pdf.parse(BANGLA)


def test_a_slow_tool_is_killed_at_its_time_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(pdf, "_PDFTOTEXT", _fake_tool(tmp_path, "exec sleep 30"))
    monkeypatch.setattr(pdf, "_POPPLER_TIMEOUT_S", 0.5)
    started = time.monotonic()
    with pytest.raises(ParseRejected, match="missing or failed"):
        pdf.parse(BANGLA)
    assert time.monotonic() - started < 10


def test_endless_output_is_cut_off(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(pdf, "_PDFTOTEXT", _fake_tool(tmp_path, "exec yes"))
    with pytest.raises(ParseRejected, match="characters of text"):
        pdf.parse(BANGLA, max_chars=1000)


def _with_tool(data: bytes) -> ParsedDocument:
    """Runs in the worker: ``data`` is the path of a stand-in pdftotext."""
    pdf._PDFTOTEXT = data.decode()
    pdf._pdftotext(b"", 10)
    raise AssertionError("the worker should have been killed")


def _alive(pid: int) -> bool:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except (FileNotFoundError, ProcessLookupError):  # gone, maybe between open and read
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


@pytest.mark.skipif(not os.path.isdir("/proc"), reason="Linux only")
def test_the_tool_dies_with_a_timed_out_worker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pid_file = tmp_path / "pid"
    tool = _fake_tool(tmp_path, f"echo $$ > {pid_file}\nexec sleep 30")
    monkeypatch.setattr(ingest, "PARSE_TIMEOUT_S", 3.0)
    with pytest.raises(ParseFailed, match="more than 3 seconds"):
        anyio.run(ingest._parse, "a.pdf", tool.encode(), _with_tool, ParseQueue())
    pid = int(pid_file.read_text())
    deadline = time.monotonic() + 5
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _alive(pid)
