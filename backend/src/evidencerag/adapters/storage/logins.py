"""SQL for logins of the public demo (ADR-0069 §8). Callers own the transaction."""

from datetime import datetime

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

Conn = AsyncConnection[TupleRow]

SESSION_DAYS = 30
# An ended login is remembered this long, so that its browser is told it was signed out.
REMEMBERED_DAYS = 30


async def lock(conn: Conn, visitor: str) -> None:
    """One login or logout of a browser at a time."""
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 727003))", (visitor,))


async def get(conn: Conn, visitor: str) -> tuple[str, bool] | None:
    """The account, and whether the login is still running."""
    cur = await conn.execute(
        "SELECT account, expires_at > now() FROM logins WHERE visitor = %s", (visitor,)
    )
    row = await cur.fetchone()
    return None if row is None else (row[0], row[1])


async def put(conn: Conn, visitor: str, account: str) -> None:
    await conn.execute(
        "INSERT INTO logins (visitor, account, expires_at)"
        " VALUES (%s, %s, now() + make_interval(days => %s))"
        " ON CONFLICT (visitor) DO UPDATE"
        " SET account = EXCLUDED.account, expires_at = EXCLUDED.expires_at",
        (visitor, account, SESSION_DAYS),
    )


async def delete(conn: Conn, visitor: str) -> None:
    await conn.execute("DELETE FROM logins WHERE visitor = %s", (visitor,))


async def browsers_of(conn: Conn, account: str) -> list[str]:
    cur = await conn.execute("SELECT visitor FROM logins WHERE account = %s", (account,))
    return [r[0] for r in await cur.fetchall()]


async def delete_account(conn: Conn, account: str) -> None:
    await conn.execute("DELETE FROM logins WHERE account = %s", (account,))


async def delete_long_ended(conn: Conn, now: datetime | None) -> None:
    await conn.execute(
        "DELETE FROM logins WHERE expires_at <"
        " COALESCE(%s::timestamptz, now()) - make_interval(days => %s)",
        (now, REMEMBERED_DAYS),
    )


async def move_owned(conn: Conn, source: str, target: str) -> None:
    """Everything of ``source`` becomes ``target``'s: collections, chats and the usage counted
    against it (added to what ``target`` has, whatever the limit). Running answers and builds
    hang on ids, so they carry on. Usage last: its rows are the last locks anyone takes."""
    await conn.execute("UPDATE collections SET owner = %s WHERE owner = %s", (target, source))
    await conn.execute("UPDATE conversations SET owner = %s WHERE owner = %s", (target, source))
    await conn.execute(
        "WITH gone AS (DELETE FROM usage WHERE scope = 'owner' AND subject = %s"
        " RETURNING day, kind, used)"
        " INSERT INTO usage AS u (day, scope, subject, kind, used)"
        " SELECT day, 'owner', %s, kind, used FROM gone"
        " ON CONFLICT (day, scope, subject, kind) DO UPDATE SET used = u.used + EXCLUDED.used",
        (source, target),
    )
