"""Bounds on the expensive part of an upload: reading PDFs and large text files (ADR-0051).

Files are read in two lanes of one worker each, so a small file never waits behind large ones.
Each lane admits a few upload requests; beyond that the request is refused, because work can
arrive far faster than it is done and every waiting request holds its files in memory.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import PurePosixPath
from typing import Literal

import anyio

from evidencerag.services.errors import UploadBusy

Lane = Literal["small", "large"]

# Smaller text files parse in a thread: a few tens of milliseconds and little memory.
LIGHT_TEXT_BYTES = 256 * 1024
# About 150 dense pages, or 15 s of reading.
SMALL_FILE_BYTES = 1024 * 1024


# Upload requests a lane holds at once, reading or waiting.
ADMITTED: dict[Lane, int] = {"small": 8, "large": 3}


def lane_for(filename: str, size: int) -> Lane | None:
    """The lane a file is read in; None for text small enough to read in a thread."""
    if PurePosixPath(filename).suffix.lower() != ".pdf" and size <= LIGHT_TEXT_BYTES:
        return None
    return "small" if size <= SMALL_FILE_BYTES else "large"


class ParseQueue:
    """One per process. Used from the event loop only, so the counts need no lock."""

    def __init__(self) -> None:
        self._admitted: dict[Lane, int] = dict.fromkeys(ADMITTED, 0)
        self._slots: dict[Lane, anyio.CapacityLimiter] = {}

    @contextmanager
    def admit(self, lanes: set[Lane]) -> Iterator[None]:
        """Hold a place for one upload request; a request with any large file counts as large.

        Raises:
            UploadBusy: the lane is full.
        """
        if not lanes:
            yield
            return
        lane: Lane = "large" if "large" in lanes else "small"
        if self._admitted[lane] >= ADMITTED[lane]:
            raise UploadBusy("The server is busy reading other files; retry shortly")
        self._admitted[lane] += 1
        try:
            yield
        finally:
            self._admitted[lane] -= 1

    def slot(self, lane: Lane) -> anyio.CapacityLimiter:
        """One file at a time per lane."""
        if lane not in self._slots:
            self._slots[lane] = anyio.CapacityLimiter(1)
        return self._slots[lane]
