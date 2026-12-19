"""Every SQL statement in slug-derived code must match Alfred's schema.

Prepares (doesn't run) each query string found in the copied modules against a
fresh, fully migrated database, so a missing table or column fails CI instead
of a command on Discord.
"""

import os
import pathlib
import re

import asyncpg
import pytest

from bot import db

# Only schema mismatches count. Syntax errors here mean the extractor grabbed
# a fragment (help text, a query split across strings), not a real problem.
SCHEMA_ERRORS = (
    asyncpg.UndefinedTableError,
    asyncpg.UndefinedColumnError,
    asyncpg.UndefinedFunctionError,
    asyncpg.UndefinedObjectError,
    asyncpg.InvalidSchemaNameError,
    asyncpg.InvalidColumnReferenceError,  # ON CONFLICT (...) with no matching unique key
)

DB_URL = os.environ.get("TEST_DATABASE_URL")
ROOTS = (
    "cogs/modtools", "cogs/setup", "cogs/security", "cogs/stats", "cogs/economy",
    "cogs/games", "cogs/family", "cogs/roleplay", "cogs/music", "bot/slug",
)  # fmt: skip
SQL = re.compile(
    r'"""\s*((?:SELECT|INSERT|UPDATE|DELETE|WITH)\b.*?)"""'
    r'|"((?:SELECT|INSERT|UPDATE|DELETE) [^"]+)"',
    re.S | re.I,
)


def queries():
    for root in ROOTS:
        for path in sorted(pathlib.Path(root).rglob("*.py")):
            for m in SQL.finditer(path.read_text()):
                q = (m.group(1) or m.group(2)).strip()
                # Skip strings built at runtime ({...}) and fragments without a table.
                if "{" in q or not re.search(r"\b(FROM|INTO|UPDATE)\b", q, re.I):
                    continue
                yield f"{path}:{q[:60]!r}", q


@pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set")
async def test_slug_queries_match_schema():
    pool = await db.connect(DB_URL, 1, 2)
    failures = []
    try:
        await db.migrate(pool)
        async with pool.acquire() as conn:
            for where, q in queries():
                try:
                    await conn.prepare(q)
                    if re.search(r"\bON\s+CONFLICT\b", q, re.I):
                        # ON CONFLICT keys are only checked when planning; this plans
                        # without running (Postgres 16+).
                        await conn.execute(f"EXPLAIN (GENERIC_PLAN) {q}")
                except SCHEMA_ERRORS as e:
                    failures.append(f"{where}: {type(e).__name__}: {e}")
                except asyncpg.PostgresError:
                    pass
    finally:
        await pool.close()
    assert not failures, "\n".join(failures)


@pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set")
async def test_every_table_has_a_key_and_ids_number_themselves():
    """slug's baseline declares some tables without keys; later CREATE TABLE IF NOT
    EXISTS can't add them. Without a key, ON CONFLICT DO NOTHING lets duplicates in."""
    pool = await db.connect(DB_URL, 1, 2)
    try:
        await db.migrate(pool)
        keyless = await pool.fetch(
            """SELECT c.oid::regclass::text AS t FROM pg_class c
               JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE c.relkind = 'r' AND n.nspname NOT IN ('pg_catalog', 'information_schema')
                 AND NOT EXISTS (SELECT 1 FROM pg_index i
                                 WHERE i.indrelid = c.oid AND i.indisunique)"""
        )
        no_default = await pool.fetch(
            """SELECT table_schema || '.' || table_name AS t FROM information_schema.columns
               WHERE column_name = 'id' AND is_nullable = 'NO' AND column_default IS NULL
                 AND is_identity = 'NO'
                 AND table_schema NOT IN ('pg_catalog', 'information_schema')"""
        )
    finally:
        await pool.close()
    assert not keyless, f"tables without a primary/unique key: {[r['t'] for r in keyless]}"
    assert not no_default, f"id columns with no default: {[r['t'] for r in no_default]}"
