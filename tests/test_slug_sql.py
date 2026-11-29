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
)

DB_URL = os.environ.get("TEST_DATABASE_URL")
ROOTS = ("cogs/modtools", "cogs/setup", "bot/slug")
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
                except SCHEMA_ERRORS as e:
                    failures.append(f"{where}: {type(e).__name__}: {e}")
                except asyncpg.PostgresError:
                    pass
    finally:
        await pool.close()
    assert not failures, "\n".join(failures)
