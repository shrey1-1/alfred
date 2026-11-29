"""Postgres pool, migrations, and per-server settings."""

import logging
from pathlib import Path

import asyncpg

log = logging.getLogger(__name__)
MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


async def connect(dsn: str, min_size: int = 2, max_size: int = 10) -> asyncpg.Pool:
    return await asyncpg.create_pool(dsn, min_size=min_size, max_size=max_size)


def _sql_files(directory: Path) -> list[tuple[str, str]]:
    # Blocking reads are fine here: a few small files, once at startup.
    return [(p.name, p.read_text()) for p in sorted(directory.glob("*.sql"))]


async def migrate(pool: asyncpg.Pool, directory: Path = MIGRATIONS) -> list[str]:
    """Apply pending NNN_name.sql files in order, each in its own transaction."""
    applied_now = []
    async with pool.acquire() as conn:
        # Serialise concurrent starts (e.g. two containers during a deploy).
        await conn.execute("SELECT pg_advisory_lock(7201)")
        try:
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                " name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )
            done = {r["name"] for r in await conn.fetch("SELECT name FROM schema_migrations")}
            for name, sql in _sql_files(directory):
                if name in done:
                    continue
                async with conn.transaction():
                    await conn.execute(sql)
                    await conn.execute("INSERT INTO schema_migrations (name) VALUES ($1)", name)
                log.info("applied migration %s", name)
                applied_now.append(name)
        finally:
            await conn.execute("SELECT pg_advisory_unlock(7201)")
    return applied_now


class GuildSettings:
    """Cached per-server settings, one column of guild_settings each.

    Writes go to the database first. Column names are checked against the
    table itself, so they are never user input in the SQL.
    """

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        self._cache: dict[tuple[int, str], object] = {}
        self._columns: set[str] = set()

    async def _check(self, column: str) -> None:
        if not self._columns:
            rows = await self.pool.fetch(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_name = 'guild_settings'"
            )
            self._columns = {r["column_name"] for r in rows} - {"guild_id"}
        if column not in self._columns:
            raise KeyError(f"unknown guild setting {column!r}")

    async def get(self, guild_id: int, column: str):
        key = (guild_id, column)
        if key not in self._cache:
            await self._check(column)
            self._cache[key] = await self.pool.fetchval(
                f"SELECT {column} FROM guild_settings WHERE guild_id = $1", guild_id
            )
        return self._cache[key]

    async def set(self, guild_id: int, column: str, value) -> None:
        await self._check(column)
        await self.pool.execute(
            f"INSERT INTO guild_settings (guild_id, {column}) VALUES ($1, $2)"
            f" ON CONFLICT (guild_id) DO UPDATE SET {column} = $2, updated_at = now()",
            guild_id,
            value,
        )
        self._cache[(guild_id, column)] = value
