import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import psycopg

DEFAULT_DIR = Path(__file__).parent / "migrations"
LOCK_ID = 727_001

MIGRATION_PATTERN = re.compile(r"^(\d{4})_(.+)\.sql$")


class MigrationError(Exception):
    pass


class ChecksumMismatchError(MigrationError):
    pass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path
    checksum: str


@dataclass(frozen=True)
class MigrationResult:
    version: int
    name: str
    status: Literal["applied", "skipped"]


TRANSACTION_CONTROL = frozenset(
    {"BEGIN", "COMMIT", "ROLLBACK", "START", "SAVEPOINT", "END", "ABORT"}
)
_DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")


def _is_ident_char(ch: str) -> bool:
    return ch.isalnum() or ch in "_$"


def _strip_literals_and_comments(sql: str) -> str:
    """Blank out comments, quoted strings/identifiers and dollar-quoted bodies."""
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        two = sql[i : i + 2]
        ch = sql[i]
        if two == "--":
            end = sql.find("\n", i)
            i = n if end == -1 else end
        elif two == "/*":
            depth, i = 1, i + 2
            while i < n and depth:
                if sql[i : i + 2] == "/*":
                    depth, i = depth + 1, i + 2
                elif sql[i : i + 2] == "*/":
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            out.append(" ")
        elif ch in "'\"":
            escape_string = (
                ch == "'"
                and i > 0
                and sql[i - 1] in "Ee"
                and (i < 2 or not _is_ident_char(sql[i - 2]))
            )
            i += 1
            while i < n:
                if escape_string and sql[i] == "\\":
                    i += 2
                    continue
                if sql[i] == ch:
                    if sql[i + 1 : i + 2] == ch:  # doubled quote escape
                        i += 2
                        continue
                    break
                i += 1
            i += 1
            out.append(" ")
        elif (
            ch == "$"
            and (i == 0 or not _is_ident_char(sql[i - 1]))
            and (tag := _DOLLAR_TAG.match(sql, i))
        ):
            end = sql.find(tag.group(0), tag.end())
            i = n if end == -1 else end + len(tag.group(0))
            out.append(" ")
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def find_transaction_control(sql: str) -> str | None:
    """Return the first transaction-control keyword used as a statement, else None."""
    for statement in _strip_literals_and_comments(sql).split(";"):
        words = statement.split()
        if not words:
            continue
        first = words[0].upper()
        if first in TRANSACTION_CONTROL:
            return first
        # PREPARE alone is a legitimate prepared statement; only PREPARE TRANSACTION is control.
        if first == "PREPARE" and len(words) > 1 and words[1].upper() == "TRANSACTION":
            return "PREPARE TRANSACTION"
    return None


def discover(directory: Path) -> list[Migration]:
    migrations: list[Migration] = []
    seen_versions: set[int] = set()

    for path in sorted(directory.glob("*.sql")):
        match = MIGRATION_PATTERN.fullmatch(path.name)

        if match is None:
            raise MigrationError(f"Invalid migration filename: {path.name}. Expected NNNN_name.sql")

        version = int(match.group(1))
        name = match.group(2)

        if version in seen_versions:
            raise MigrationError(f"Duplicate migration version {version}: {path.name}")

        seen_versions.add(version)

        content = path.read_bytes()
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise MigrationError(f"Migration {path.name} is not valid UTF-8") from exc
        keyword = find_transaction_control(text)
        if keyword is not None:
            raise MigrationError(
                f"Migration {path.name} contains transaction control ({keyword}); "
                "the runner wraps each migration in its own transaction"
            )

        checksum = hashlib.sha256(content).hexdigest()

        migrations.append(
            Migration(
                version=version,
                name=name,
                path=path,
                checksum=checksum,
            )
        )

    return sorted(migrations, key=lambda migration: migration.version)


def run_migrations(
    database_url: str,
    directory: Path = DEFAULT_DIR,
) -> list[MigrationResult]:
    migrations = discover(directory)
    results: list[MigrationResult] = []

    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))

        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    filename TEXT NOT NULL,
                    checksum TEXT NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )

            applied = {
                version: checksum
                for version, checksum in conn.execute(
                    "SELECT version, checksum FROM schema_migrations"
                ).fetchall()
            }

            file_versions = {m.version for m in migrations}
            missing = sorted(set(applied) - file_versions)
            if missing:
                raise MigrationError(
                    f"Applied migration version(s) {missing} have no file in {directory}. "
                    "This code is older than the database: rebuild the image "
                    "(docker compose --profile app up -d --build; "
                    "for production see docs/deploy.md) "
                    "or update the checkout."
                )

            max_applied = max(applied, default=0)
            for migration in migrations:
                if migration.version not in applied and migration.version < max_applied:
                    raise MigrationError(
                        f"Migration {migration.path.name} is out of order: version "
                        f"{migration.version} is lower than the highest applied ({max_applied})"
                    )

            for migration in migrations:
                if migration.version in applied:
                    if applied[migration.version] != migration.checksum:
                        raise ChecksumMismatchError(
                            f"Migration {migration.path.name} has changed after being applied"
                        )

                    results.append(
                        MigrationResult(
                            version=migration.version,
                            name=migration.name,
                            status="skipped",
                        )
                    )
                    continue

                with conn.transaction():
                    conn.execute(migration.path.read_bytes())

                    conn.execute(
                        """
                        INSERT INTO schema_migrations
                            (version, filename, checksum)
                        VALUES (%s, %s, %s)
                        """,
                        (
                            migration.version,
                            migration.path.name,
                            migration.checksum,
                        ),
                    )

                results.append(
                    MigrationResult(
                        version=migration.version,
                        name=migration.name,
                        status="applied",
                    )
                )

        finally:
            conn.execute(
                "SELECT pg_advisory_unlock(%s)",
                (LOCK_ID,),
            )

    return results
