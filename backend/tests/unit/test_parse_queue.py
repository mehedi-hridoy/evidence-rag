"""The bounds on reading files: lanes, admission, deadline and abandoned requests (ADR-0051)."""

import random
import time
from pathlib import Path
from uuid import uuid4

import anyio
import pytest

from evidencerag.domain.document import ParsedDocument
from evidencerag.services import ingest
from evidencerag.services.errors import UploadAbandoned, UploadBusy
from evidencerag.services.parse_queue import ADMITTED, ParseQueue, lane_for

MIB = 1024 * 1024


def test_lanes_by_type_and_size() -> None:
    assert lane_for("a.md", 256 * 1024) is None
    assert lane_for("a.md", 256 * 1024 + 1) == "small"
    assert lane_for("a.PDF", 10) == "small"
    assert lane_for("a.pdf", MIB) == "small"
    assert lane_for("a.txt", MIB + 1) == "large"


def test_a_full_lane_refuses_and_frees_its_place_afterwards() -> None:
    queue = ParseQueue()
    held = [queue.admit({"large", "small"}) for _ in range(ADMITTED["large"])]
    for place in held:
        place.__enter__()
    with pytest.raises(UploadBusy), queue.admit({"large"}):
        pass
    # Small files have their own places, and light ones need none.
    with queue.admit({"small"}), queue.admit(set()):
        pass
    held[0].__exit__(None, None, None)
    with queue.admit({"large"}):
        pass


def _stuck(data: bytes) -> ParsedDocument:
    time.sleep(30)
    raise AssertionError("the worker should have been killed")


def _quick(data: bytes) -> ParsedDocument:
    from evidencerag.adapters.parsers.text import parse

    return parse(b"ok")


def test_a_small_file_does_not_wait_behind_a_large_one() -> None:
    async def main() -> float:
        queue = ParseQueue()
        async with anyio.create_task_group() as group:
            group.start_soon(ingest._parse, "big.pdf", b"x" * (MIB + 1), _stuck, queue)
            await anyio.sleep(0.5)
            started = time.perf_counter()
            await ingest._parse("small.pdf", b"x", _quick, queue)
            took = time.perf_counter() - started
            group.cancel_scope.cancel()
        return took

    assert anyio.run(main) < 10


def test_leaving_drops_queued_work_and_stops_the_running_parse() -> None:
    """Two requests whose clients leave: neither keeps the slot from the next one."""

    async def main() -> float:
        queue = ParseQueue()
        left = anyio.Event()

        async def request(parser) -> None:  # type: ignore[no-untyped-def]
            with pytest.raises(UploadAbandoned):
                await ingest._unless_abandoned(
                    lambda: ingest._parse("a.pdf", b"x", parser, queue), left.wait
                )

        async with anyio.create_task_group() as group:
            group.start_soon(request, _stuck)  # parsing
            group.start_soon(request, _stuck)  # waiting
            await anyio.sleep(1.0)
            left.set()
        started = time.perf_counter()
        await ingest._parse("next.pdf", b"x", _quick, queue)
        assert queue.slot("small").borrowed_tokens == 0
        return time.perf_counter() - started

    assert anyio.run(main) < 10


class _Pool:
    """Just enough of a pool for the collection check that precedes parsing."""

    def connection(self):  # type: ignore[no-untyped-def]
        class Connection:
            async def __aenter__(self):  # type: ignore[no-untyped-def]
                return None

            async def __aexit__(self, *_):  # type: ignore[no-untyped-def]
                return None

        return Connection()


def test_the_request_has_a_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exists(conn, collection_id) -> bool:  # type: ignore[no-untyped-def]
        return True

    monkeypatch.setattr(ingest.collections_repo, "exists", exists)
    files = [ingest.IncomingFile(filename="a.pdf", data=b"x")]

    async def main() -> None:
        await ingest.ingest_documents(_Pool(), {".pdf": _stuck}, uuid4(), files, deadline_s=1.0)  # type: ignore[arg-type]

    started = time.perf_counter()
    with pytest.raises(ingest.UploadTimedOut, match="more than 1 seconds"):
        anyio.run(main)
    assert time.perf_counter() - started < 10


def _children() -> set[int]:
    found: set[int] = set()
    for task in Path("/proc/self/task").iterdir():
        for pid in (task / "children").read_text().split():
            state = Path(f"/proc/{pid}/stat")
            if state.exists() and state.read_text().rsplit(")", 1)[1].split()[0] != "Z":
                found.add(int(pid))
    return found


def test_leaving_while_a_worker_starts_leaves_no_worker_behind() -> None:
    """Both lanes, 20 clients each, gone within 100 ms: at most one pooled worker per lane."""

    async def main() -> int:
        queue = ParseQueue()
        before = _children()

        async def clients(data: bytes, seed: int) -> None:
            delays = random.Random(seed)
            for _ in range(20):
                with anyio.move_on_after(delays.uniform(0, 0.1)):
                    await ingest._parse("a.pdf", data, _stuck, queue)

        async with anyio.create_task_group() as group:
            group.start_soon(clients, b"x", 1)
            group.start_soon(clients, b"x" * (MIB + 1), 2)
        await anyio.sleep(1.0)
        left = len(_children() - before)
        assert queue.slot("small").borrowed_tokens == 0
        assert queue.slot("large").borrowed_tokens == 0
        await ingest._parse("next.pdf", b"x", _quick, queue)
        return left

    assert anyio.run(main) <= 2
