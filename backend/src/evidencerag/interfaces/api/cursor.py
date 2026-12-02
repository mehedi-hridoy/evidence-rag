"""Opaque pagination cursors: base64url of a UUID (the keyset position)."""

import base64
import binascii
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
