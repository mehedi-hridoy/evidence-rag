"""Opaque pagination cursors: base64url of a UUID (the keyset position)."""

import base64
import binascii
from datetime import datetime
from uuid import UUID


class InvalidCursor(ValueError):
    pass


def encode_cursor(value: UUID) -> str:
    return base64.urlsafe_b64encode(value.bytes).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> UUID:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        if len(raw) != 16 or encode_cursor(UUID(bytes=raw)) != cursor:
            raise InvalidCursor("Invalid cursor")
        return UUID(bytes=raw)
    except (binascii.Error, ValueError) as exc:
        raise InvalidCursor("Invalid cursor") from exc


def encode_keyset(ts: datetime, value: UUID) -> str:
    """Cursor for a ``(timestamp, id)`` keyset (conversations by last activity)."""
    raw = f"{ts.isoformat()}|{value}".encode()
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_keyset(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("utf-8")
        stamp, _, ident = raw.partition("|")
        ts = datetime.fromisoformat(stamp)
        if ts.tzinfo is None:
            raise InvalidCursor("Invalid cursor")
        value = UUID(ident)
        if encode_keyset(ts, value) != cursor:
            raise InvalidCursor("Invalid cursor")
        return ts, value
    except (binascii.Error, ValueError) as exc:
        raise InvalidCursor("Invalid cursor") from exc
