from evidencerag.domain.document import ParsedDocument, Section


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
