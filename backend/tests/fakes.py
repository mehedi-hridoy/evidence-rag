import hashlib
import io
import random
import time
from collections.abc import Sequence

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from evidencerag.domain.chunk import Chunk
from evidencerag.domain.document import ParsedDocument, Section
from evidencerag.domain.ids import DocumentId
from evidencerag.domain.index_build import ChunkerSpec


def fake_parser(data: bytes) -> ParsedDocument:
    """Trivial stand-in for the real parsers: one section, text = decoded bytes."""
    text = data.decode("utf-8")
    if text.startswith("FAIL"):
        raise ValueError("cannot parse")
    return ParsedDocument(
        text=text,
        sections=(Section(heading_path=(), start=0, end=len(text)),),
        parser_version="fake-1",
    )


# --- index-build test doubles. FAKES: they are not the real chunker (#41) or tokenizer. ---


class FakeTokenizer:
    """Whitespace-token spans; counts calls."""

    def __init__(self) -> None:
        self.calls = 0

    def token_spans(self, text: str) -> list[tuple[int, int]]:
        self.calls += 1
        spans: list[tuple[int, int]] = []
        i = 0
        for word in text.split():
            start = text.index(word, i)
            spans.append((start, start + len(word)))
            i = start + len(word)
        return spans


def fake_chunker(size: int = 10, version: str = "fake-1") -> ChunkerSpec:
    """TEST-ONLY chunker: consecutive windows of `size` characters, ord per document."""

    def fn(
        *,
        document_id: DocumentId,
        text: str,
        sections: Sequence[Section],
        tokens: Sequence[tuple[int, int]],
    ) -> list[Chunk]:
        return [
            Chunk(
                document_id=document_id,
                ord=n,
                start=s,
                end=min(s + size, len(text)),
                token_count=1,
                heading_path=(),
                text=text[s : s + size],
            )
            for n, s in enumerate(range(0, len(text), size))
        ]

    return ChunkerSpec(name="fake-window", version=version, params={"size": size}, fn=fn)


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def make_pdf(pages: list[str | None], base_font: str = "Helvetica") -> bytes:
    """Hand-built text PDF: one Helvetica content stream per page (None = blank page)."""
    w = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject(f"/{base_font}"),
        }
    )
    if base_font != "Helvetica":  # pdfminer reads the font name from the descriptor
        font[NameObject("/FontDescriptor")] = w._add_object(
            DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/FontDescriptor"),
                    NameObject("/FontName"): NameObject(f"/{base_font}"),
                    NameObject("/Flags"): NumberObject(32),
                }
            )
        )
    font_ref = w._add_object(font)
    for content in pages:
        page = w.add_blank_page(width=200, height=200)
        if content is None:
            continue
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 10 100 Td ({content}) Tj ET".encode())
        page[NameObject("/Contents")] = w._add_object(stream)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def make_dense_pdf(pages: int, *, lines: int = 50, pad_bytes: int = 0) -> bytes:
    """Text-heavy PDF of ``pages`` pages (about 4,500 characters each), padded with one
    image per page of incompressible bytes so the file is about ``pad_bytes`` larger."""
    w = PdfWriter()
    font = w._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
    )
    side = int((pad_bytes // pages) ** 0.5) if pad_bytes else 0
    rng = random.Random(0)
    for number in range(pages):
        page = w.add_blank_page(width=612, height=792)
        text = "".join(
            f"BT /F1 8 Tf 30 {760 - 14 * i} Td (Page {number} line {i}: the quick brown fox "
            "jumps over the lazy dog and reads the leave policy again.) Tj ET\n"
            for i in range(lines)
        )
        resources = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        if side:
            image = DecodedStreamObject()
            image.set_data(rng.randbytes(side * side))
            image.update(
                {
                    NameObject("/Type"): NameObject("/XObject"),
                    NameObject("/Subtype"): NameObject("/Image"),
                    NameObject("/Width"): NumberObject(side),
                    NameObject("/Height"): NumberObject(side),
                    NameObject("/ColorSpace"): NameObject("/DeviceGray"),
                    NameObject("/BitsPerComponent"): NumberObject(8),
                }
            )
            resources[NameObject("/XObject")] = DictionaryObject(
                {NameObject("/Im1"): w._add_object(image)}
            )
            text += "q 100 0 0 100 30 20 cm /Im1 Do Q\n"
        stream = DecodedStreamObject()
        stream.set_data(text.encode())
        page[NameObject("/Contents")] = w._add_object(stream)
        page[NameObject("/Resources")] = resources
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def slow_parser(data: bytes) -> ParsedDocument:
    """Stands for a file that takes far too long to read (the worker gets killed)."""
    time.sleep(60)
    return fake_parser(data)
