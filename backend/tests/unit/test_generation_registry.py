"""GenerationRegistry lifecycle without a database: cancel/shutdown before the first step."""

import asyncio
from uuid import uuid4

from evidencerag.core.events import GenerationStarted
from evidencerag.domain.conversation import GenerationStatus
from evidencerag.services.generations import GenerationRegistry, LiveGeneration, failure_info


def _body(log: list[str]):  # type: ignore[no-untyped-def]
    async def body(live: LiveGeneration) -> None:
        live.emit(GenerationStarted(generation_id=str(live.id), message_id="m"))
        if live.cancel_requested:
            log.append("interrupted" if live.interrupt else "cancelled")
            live.final_status = GenerationStatus.CANCELLED
            return
        log.append("ran")
        await asyncio.sleep(30)

    return body


def test_cancel_before_first_step_still_runs_the_body_and_cleans_up() -> None:
    async def main() -> None:
        reg = GenerationRegistry(cancel_wait_s=2.0)
        log: list[str] = []
        gid = uuid4()
        reg.start(gid, _body(log))
        status = await reg.cancel(gid)  # no await between start and cancel
        assert log == ["cancelled"]
        assert status is GenerationStatus.CANCELLED
        assert not reg.is_live(gid)
        assert await reg.cancel(gid) is None

    asyncio.run(main())


def test_shutdown_before_first_step_marks_interrupt() -> None:
    async def main() -> None:
        reg = GenerationRegistry(cancel_wait_s=2.0)
        log: list[str] = []
        gid = uuid4()
        reg.start(gid, _body(log))
        await reg.shutdown(2.0)
        assert log == ["interrupted"]
        assert not reg.is_live(gid)

    asyncio.run(main())


def test_cancel_after_start_cancels_the_task() -> None:
    async def main() -> None:
        reg = GenerationRegistry(cancel_wait_s=2.0)
        log: list[str] = []
        gid = uuid4()
        live = reg.start(gid, _body(log))
        await asyncio.sleep(0.05)
        assert live.started and log == ["ran"]
        await reg.cancel(gid)
        assert live.task is not None and live.task.cancelled()
        assert not reg.is_live(gid)

    asyncio.run(main())


def test_task_cancelled_before_it_starts_is_still_removed() -> None:
    async def main() -> None:
        reg = GenerationRegistry()
        gid = uuid4()
        live = reg.start(gid, _body([]))
        assert live.task is not None
        live.task.cancel()
        await asyncio.wait({live.task})
        assert not reg.is_live(gid) and live.log.closed

    asyncio.run(main())


def test_failure_info_is_a_closed_set() -> None:
    assert failure_info("llm_rate_limited") == (
        "llm_rate_limited",
        "The model provider is rate limiting requests.",
        True,
    )
    assert failure_info("llm_bad_request")[2] is False
    assert failure_info("llm_error")[2] is False
    assert failure_info("something_new")[0] == "internal_error"
    assert failure_info(None)[0] == "internal_error"
