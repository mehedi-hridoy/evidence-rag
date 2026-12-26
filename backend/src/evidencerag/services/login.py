"""Signing in and out on the public demo (ADR-0069 §8)."""

import hashlib

from evidencerag.adapters.storage import logins as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.domain.visitor import Visitor


async def sign_in(pool: Pool, browser: Visitor, subject: str) -> None:
    """``browser`` is the secret's own owner, never the account it may already stand for. What it
    made goes to the account; if it already stood for one, strays go to that one first."""
    account = "g:" + hashlib.sha256(subject.encode()).hexdigest()
    async with pool.connection() as conn, conn.transaction():
        await repo.lock(conn, browser.owner)
        old = await repo.get(conn, browser.owner)
        await repo.move_owned(conn, browser.owner, account if old is None else old[0])
        await repo.put(conn, browser.owner, account)


async def sign_out(pool: Pool, browser: Visitor) -> None:
    async with pool.connection() as conn, conn.transaction():
        await repo.lock(conn, browser.owner)
        old = await repo.get(conn, browser.owner)
        if old is None:
            return
        # A request in flight while signing in may have left something under the secret.
        await repo.move_owned(conn, browser.owner, old[0])
        await repo.delete(conn, browser.owner)
