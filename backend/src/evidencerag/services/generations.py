"""Live generations: in-memory event logs, subscribers, Stop and shutdown (ADR-0031).

Single process only (ADR-0031 §9). Only a generation's own task appends to its log.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Literal
from uuid import UUID

from evidencerag.adapters.storage import generations as repo
from evidencerag.adapters.storage.conversations import Conn
from evidencerag.core.claims import verification_sentences
from evidencerag.core.events import (
    Event,
    EventLog,
    GenerationCancelled,
    GenerationFailed,
    VerificationCompleted,
)
from evidencerag.domain.conversation import Citation, Generation, GenerationStatus
from evidencerag.services.errors import Busy

logger = logging.getLogger(__name__)

Phase = Literal["running", "finishing"]

# The closed set of in-stream failure codes: the single source of message and retryable for both
# the live event and the event replayed from the database.
FAILURE_MESSAGES: dict[str, tuple[str, bool]] = {
    "llm_timeout": ("The model took too long to answer.", True),
    "llm_rate_limited": ("The model provider is rate limiting requests.", True),
    "llm_provider_error": ("The model provider failed.", True),
    "search_unavailable": ("Search is not available right now. Try again in a minute.", True),
    "llm_bad_request": ("The model rejected the request.", False),
    "llm_error": ("The model failed.", False),
    "context_overflow": (
        "The question and its sources do not fit the model's context budget.",
        False,
    ),
    "interrupted": ("The server restarted or shut down during this answer.", True),
    "internal_error": ("Internal error while generating the answer.", False),
}


def failure_info(code: str | None) -> tuple[str, str, bool]:
    """``(code, message, retryable)`` with ``code`` normalised into the closed set."""
    if code not in FAILURE_MESSAGES:
        code = "internal_error"
    message, retryable = FAILURE_MESSAGES[code]
    return code, message, retryable


class LiveGeneration:
    """A running generation. The task body appends events and sets ``phase``."""

    def __init__(self, generation_id: UUID) -> None:
        self.id = generation_id
        self.log = EventLog()
        self.phase: Phase = "running"
        self.interrupt = False  # shutdown: persist failed/interrupted instead of cancelled
        self.cancel_requested = False
        self.final_status: GenerationStatus | None = None
        self.task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()

    @property
    def started(self) -> bool:
        """The task body has run its first step (``generation.started`` is emitted there)."""
        return self.log.last_seq >= 1

    def emit(self, event: Event) -> int:
        """Append and wake subscribers. Returns the event's seq."""
        seq = self.log.append(event)
        self._swap_wake()
        return seq

    def close(self) -> None:
        self.log.close()
        self._swap_wake()

    def _swap_wake(self) -> None:
        old, self._wake = self._wake, asyncio.Event()
        old.set()

    async def events(self, after: int) -> AsyncIterator[tuple[int, Event]]:
        """Replay ``seq > after`` then follow live events until the log closes. No gaps."""
        cursor = after
        while True:
            wake = self._wake  # taken before reading: an append after the read sets it
            closed = self.log.closed
            batch = self.log.since(cursor)
            for seq, event in batch:
                cursor = seq
                yield seq, event
            if closed:
                return
            await wake.wait()


class GenerationRegistry:
    def __init__(self, *, cancel_wait_s: float = 5.0) -> None:
        self._live: dict[UUID, LiveGeneration] = {}
        self._cancel_wait_s = cancel_wait_s
        self._slots = 0  # reserved + running generations (the global cap)

    @property
    def slots_in_use(self) -> int:
        return self._slots

    def reserve(self, limit: int) -> bool:
        """Take a slot synchronously (no await: race-free on the loop). False: at the cap.

        A reservation is consumed by ``start`` (released when the task ends, on any path) or
        given back with ``release``.
        """
        if self._slots >= limit:
            return False
        self._slots += 1
        return True

    def release(self) -> None:
        self._slots = max(0, self._slots - 1)

    def is_live(self, generation_id: UUID) -> bool:
        return generation_id in self._live

    def start(
        self, generation_id: UUID, coro_factory: Callable[[LiveGeneration], Awaitable[None]]
    ) -> LiveGeneration:
        live = LiveGeneration(generation_id)
        self._live[generation_id] = live
        live.task = asyncio.create_task(self._run(live, coro_factory))  # strong ref: live.task
        # Cleanup lives in a done-callback, not in _run: a task cancelled before its first step
        # never runs _run at all.
        live.task.add_done_callback(lambda _t: self._finished(live))
        return live

    def _finished(self, live: LiveGeneration) -> None:
        live.close()
        self._live.pop(live.id, None)
        self.release()  # completed, failed, cancelled, crashed or cancelled-before-start

    async def _run(
        self, live: LiveGeneration, coro_factory: Callable[[LiveGeneration], Awaitable[None]]
    ) -> None:
        try:
            await coro_factory(live)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("generation task crashed", extra={"generation_id": str(live.id)})

    def subscribe(
        self, generation_id: UUID, after_seq: int
    ) -> AsyncIterator[tuple[int, Event]] | None:
        live = self._live.get(generation_id)
        return None if live is None else live.events(after_seq)

    def request_cancel(self, generation_id: UUID) -> LiveGeneration | None:
        """Ask a live generation to stop, without waiting. None: not live.

        No ``await`` between the check and ``task.cancel()`` (atomic on the loop). A generation
        already finishing is left alone; a second request does not cancel again.
        """
        live = self._live.get(generation_id)
        if live is None or live.task is None:
            return None
        if live.phase == "running" and not live.cancel_requested:
            live.cancel_requested = True
            if live.started:
                live.task.cancel()
            # else: run_generation sees cancel_requested right after GenerationStarted and
            # takes the cancel path itself; cancelling an unstarted task would skip it entirely.
        return live

    async def cancel(self, generation_id: UUID) -> GenerationStatus | None:
        """Stop a live generation. None: not live. Otherwise the status once it settled."""
        live = self.request_cancel(generation_id)
        if live is None or live.task is None:
            return None
        await asyncio.wait({live.task}, timeout=self._cancel_wait_s)
        return live.final_status or GenerationStatus.STREAMING

    async def shutdown(self, grace_s: float) -> None:
        tasks: list[asyncio.Task[None]] = []
        for live in list(self._live.values()):
            if live.task is None:
                continue
            if live.phase == "running" and not live.cancel_requested:
                live.interrupt = True
                live.cancel_requested = True
                if live.started:
                    live.task.cancel()
            tasks.append(live.task)
        if tasks:
            await asyncio.wait(tasks, timeout=grace_s)


class Slot:
    """A lazily taken global generation slot (see ``generation_slot``)."""

    def __init__(self, registry: GenerationRegistry, limit: int) -> None:
        self._registry = registry
        self._limit = limit
        self.reserved = False
        self.handed_over = False

    def reserve(self) -> None:
        """Take the slot. Call it only once this request will really start a generation:
        after the per-conversation lock and the idempotent-replay check, so requests that end
        in 409 or a replay never hold a slot. Synchronous, so race-free on the event loop.
        Raises ``Busy`` at the cap."""
        if self.reserved:
            return
        if not self._registry.reserve(self._limit):
            raise Busy("The server is generating too many answers right now; retry shortly")
        self.reserved = True

    def started(self) -> None:
        """``registry.start`` ran: the registry now owns the slot until the task ends."""
        self.handed_over = True


@contextmanager
def generation_slot(registry: GenerationRegistry, limit: int) -> Iterator[Slot]:
    """Scope for starting a generation (send and regenerate) under the global cap.

    Call ``slot.reserve()`` at the point the request commits to starting a generation and
    ``slot.started()`` right after ``registry.start``. Any other exit gives a taken slot back.
    """
    slot = Slot(registry, limit)
    try:
        yield slot
    finally:
        if slot.reserved and not slot.handed_over:
            registry.release()


def terminal_event(generation: Generation, citations: list[Citation]) -> Event | None:
    """The one terminal event for a finished generation row; None while it is streaming."""
    status = generation.status
    if status is GenerationStatus.COMPLETED:
        return VerificationCompleted(sentences=verification_sentences(generation.text, citations))
    if status is GenerationStatus.CANCELLED:
        return GenerationCancelled(partial_length=len(generation.text))
    if status is GenerationStatus.FAILED:
        code, message, retryable = failure_info(generation.error)
        return GenerationFailed(
            code=code, message=message, retryable=retryable, partial_length=len(generation.text)
        )
    return None


async def terminal_event_from_db(
    conn: Conn, generation_id: UUID
) -> tuple[Generation, Event | None] | None:
    """Rebuild the terminal event from the row (and citations). None: no such generation."""
    generation = await repo.get(conn, generation_id)
    if generation is None:
        return None
    citations = (
        await repo.list_citations(conn, generation_id)
        if generation.status is GenerationStatus.COMPLETED
        else []
    )
    return generation, terminal_event(generation, citations)
