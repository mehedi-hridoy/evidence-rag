from uuid import UUID

import pytest

from evidencerag.adapters.storage.documents import sections_to_json
from evidencerag.domain.document import Section
from evidencerag.interfaces.api.cursor import InvalidCursor, decode_cursor, encode_cursor

ID = UUID("01926f1e-8a3b-7c4d-9e5f-0123456789ab")


def test_cursor_round_trips() -> None:
    assert decode_cursor(encode_cursor(ID)) == ID


def test_cursor_is_url_safe_and_unpadded() -> None:
    cursor = encode_cursor(ID)
    # 16 bytes -> 22 base64 chars without the "==" padding.
    assert len(cursor) == 22
    assert set(cursor) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


@pytest.mark.parametrize(
    "bad", ["", "not a cursor", "AAAA", "!!!!", encode_cursor(ID) + "A", encode_cursor(ID) + "=="]
)
def test_invalid_cursor_raises(bad: str) -> None:
    with pytest.raises(InvalidCursor):
        decode_cursor(bad)


def test_sections_to_json_shape() -> None:
    sections = (
        Section(heading_path=(), start=0, end=10),
        Section(heading_path=("A", "B"), start=10, end=25),
    )
    assert sections_to_json(sections) == [
        {"heading_path": [], "start": 0, "end": 10},
        {"heading_path": ["A", "B"], "start": 10, "end": 25},
    ]
