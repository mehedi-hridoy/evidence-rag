"""Daily limits of the public demo (ADR-0069 §5): counted per owner, per network and for the whole
site, in the same transaction as the work they pay for.

Charge LAST in a transaction. The count rows are then the last locks anyone takes, always in the
order owner, network, site, so charges cannot deadlock with each other or with other work.
"""

import math
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from evidencerag.adapters.storage import usage as repo
from evidencerag.adapters.storage.usage import Conn
from evidencerag.core.rate_limit import retry_after_seconds
from evidencerag.domain.visitor import Visitor
from evidencerag.services.errors import DailyLimit, RateLimited

Kind = Literal["questions", "passages", "files", "items"]
Scope = Literal["owner", "network", "site"]

# (what ran out, what to come back for)
_WORDS: Mapping[Kind, tuple[str, str]] = {
    "questions": ("questions", "ask again"),
    "passages": ("passages of new text", "add files again"),
    "files": ("files", "add files again"),
    "items": ("new collections and chats", "start new ones again"),
}


def _in(seconds: int) -> str:
    n, unit = (
        (math.ceil(seconds / 3600), "hour")
        if seconds >= 3600
        else (max(1, math.ceil(seconds / 60)), "minute")
    )
    return f"in {n} {unit}{'' if n == 1 else 's'}"


def limit_message(
    kind: Kind, scope: Scope, *, limit: int, used: int, wanted: int, seconds: int
) -> str:
    what, again = _WORDS[kind]
    if kind == "passages" and wanted > limit:  # no day will ever be enough
        return too_many_passages(wanted, limit)
    back = f"You can {again} {_in(seconds)}."
    whose = {
        "owner": f"your {limit} {what} for today",
        "network": f"the {limit} {what} a day that people on your network share",
        "site": f"the {limit} {what} a day that everyone using the demo shares",
    }[scope]
    if used < limit:  # something is left, but not enough for this
        return f"This needs {wanted} {what}, and only {limit - used} are left of {whose}. {back}"
    if scope == "owner":
        return f"You have used today's {limit} {what}. {back}"
    if scope == "network":
        return f"The people on your network have used today's {limit} {what} together. {back}"
    return f"The demo has used today's {limit} {what} for everyone together. {back}"


def too_many_passages(wanted: int, limit: int) -> str:
    return (
        f"These files make {wanted} passages and the demo takes {limit} a day. Remove a file"
        " from this collection, or start a new chat with fewer files."
    )


@dataclass(frozen=True, slots=True)
class Receipt:
    """What one charge counted, so that the same rows can be given back."""

    day: date
    subjects: tuple[tuple[Scope, str], ...]
    kind: Kind
    n: int


class Quota:
    """``limits``: per kind, the (owner, network, site) numbers for one Pacific day."""

    def __init__(
        self,
        limits: Mapping[Kind, tuple[int, int, int]],
        *,
        questions_per_min: int,
        clock: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limits = dict(limits)
        self._per_min = questions_per_min
        self._accepted: deque[float] = deque()  # when, within the last 60 seconds
        self._monotonic = monotonic
        self.clock = clock  # None: the database's clock

    def _take_a_place_in_the_minute(self) -> None:
        """At most ``questions_per_min`` in ANY 60 seconds (a token bucket would let almost
        twice that through in its first minute)."""
        now = self._monotonic()
        while self._accepted and now - self._accepted[0] >= 60.0:
            self._accepted.popleft()
        if len(self._accepted) >= self._per_min:
            seconds = retry_after_seconds(60.0 - (now - self._accepted[0]))
            raise RateLimited(
                f"The demo is busy. Ask again in {seconds} seconds.", retry_after_s=seconds
            )
        self._accepted.append(now)

    async def charge(self, conn: Conn, visitor: Visitor, kind: Kind, n: int = 1) -> Receipt | None:
        """Count ``n`` on all three scopes, inside the caller's transaction.

        Raises DailyLimit or RateLimited; the caller's transaction must then roll back, which
        also undoes the scopes already counted.
        """
        if n <= 0:
            return None
        day, seconds = await repo.pacific_day(conn, None if self.clock is None else self.clock())
        scopes: tuple[tuple[Scope, str], ...] = (
            ("owner", visitor.owner),
            ("network", visitor.network),
            ("site", ""),
        )
        for (scope, subject), limit in zip(scopes, self._limits[kind], strict=True):
            if not await repo.add(
                conn, day=day, scope=scope, subject=subject, kind=kind, n=n, limit=limit
            ):
                used = await repo.used(conn, day=day, scope=scope, subject=subject, kind=kind)
                raise DailyLimit(
                    limit_message(kind, scope, limit=limit, used=used, wanted=n, seconds=seconds),
                    retry_after_s=seconds,
                )
        if kind == "questions":  # only an accepted question takes one of the minute's places
            self._take_a_place_in_the_minute()
        return Receipt(day, scopes, kind, n)

    async def refund(self, conn: Conn, receipt: Receipt, n: int) -> None:
        """Give ``n`` of a charge back, to the day and subjects that were charged."""
        for scope, subject in receipt.subjects:
            await repo.take_back(
                conn, day=receipt.day, scope=scope, subject=subject, kind=receipt.kind, n=n
            )


@dataclass(frozen=True, slots=True)
class Meter:
    """The quota of one request's visitor."""

    quota: Quota
    visitor: Visitor

    async def charge(self, conn: Conn, kind: Kind, n: int = 1) -> Receipt | None:
        return await self.quota.charge(conn, self.visitor, kind, n)

    async def refund(self, conn: Conn, receipt: Receipt, n: int) -> None:
        await self.quota.refund(conn, receipt, n)
