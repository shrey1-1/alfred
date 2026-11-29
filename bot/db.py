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
    """Cached per-server settings. Every write goes to the database first."""

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        self._prefix: dict[int, str | None] = {}

    async def prefix(self, guild_id: int) -> str | None:
        if guild_id not in self._prefix:
            self._prefix[guild_id] = await self.pool.fetchval(
                "SELECT prefix FROM guild_settings WHERE guild_id = $1", guild_id
            )
        return self._prefix[guild_id]

    async def set_prefix(self, guild_id: int, prefix: str | None) -> None:
        await self.pool.execute(
            "INSERT INTO guild_settings (guild_id, prefix) VALUES ($1, $2)"
            " ON CONFLICT (guild_id) DO UPDATE SET prefix = $2, updated_at = now()",
            guild_id,
            prefix,
        )
        self._prefix[guild_id] = prefix
