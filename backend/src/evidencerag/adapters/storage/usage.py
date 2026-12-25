"""SQL for the daily usage counts (ADR-0069 §5). Callers own the transaction."""

from datetime import date, datetime

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

Conn = AsyncConnection[TupleRow]


async def pacific_day(conn: Conn, at: datetime | None) -> tuple[date, int]:
    """The Pacific day of ``at`` (None: now) and the seconds left in it, DST included."""
    cur = await conn.execute(
        "SELECT (t.at AT TIME ZONE 'America/Los_Angeles')::date,"
        " ceil(EXTRACT(EPOCH FROM ((((t.at AT TIME ZONE 'America/Los_Angeles')::date + 1)"
        "::timestamp AT TIME ZONE 'America/Los_Angeles') - t.at)))::int"
        " FROM (SELECT COALESCE(%s::timestamptz, now()) AS at) t",
        (at,),
    )
    row = await cur.fetchone()
    assert row is not None
    return row[0], row[1]


async def add(
    conn: Conn, *, day: date, scope: str, subject: str, kind: str, n: int, limit: int
) -> bool:
    """Count ``n`` more unless that passes ``limit``. The row stays locked until the transaction
    ends, so concurrent requests queue here and none can overshoot."""
    if n > limit:
        return False
    cur = await conn.execute(
        "INSERT INTO usage AS u (day, scope, subject, kind, used) VALUES (%s, %s, %s, %s, %s)"
        " ON CONFLICT (day, scope, subject, kind) DO UPDATE SET used = u.used + EXCLUDED.used"
        " WHERE u.used + EXCLUDED.used <= %s RETURNING used",
        (day, scope, subject, kind, n, limit),
    )
    return await cur.fetchone() is not None


async def take_back(conn: Conn, *, day: date, scope: str, subject: str, kind: str, n: int) -> None:
    """Undo ``n`` of an earlier ``add``, never below 0."""
    await conn.execute(
        "UPDATE usage SET used = GREATEST(used - %s, 0)"
        " WHERE day = %s AND scope = %s AND subject = %s AND kind = %s",
        (n, day, scope, subject, kind),
    )


async def used(conn: Conn, *, day: date, scope: str, subject: str, kind: str) -> int:
    cur = await conn.execute(
        "SELECT used FROM usage WHERE day = %s AND scope = %s AND subject = %s AND kind = %s",
        (day, scope, subject, kind),
    )
    row = await cur.fetchone()
    return 0 if row is None else row[0]


async def delete_before(conn: Conn, day: date) -> int:
    cur = await conn.execute("DELETE FROM usage WHERE day < %s", (day,))
    return cur.rowcount
