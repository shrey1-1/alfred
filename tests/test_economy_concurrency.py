"""Phase 6 goal: balances stay correct when commands run at the same time.

Each test fires many operations at one account at once against a real Postgres and
checks the result is exact: nothing created, nothing lost, nothing negative. These are
the helpers every economy command goes through; slug's versions failed most of these.
"""

import asyncio
import os

import pytest

from bot import db
from cogs.economy.helpers import (
    add_to_inventory,
    add_xp,
    claim_cooldown,
    ensure_account,
    remove_currency,
    remove_from_inventory,
    transfer,
)
from cogs.economy.modules.shares.helpers import add_shares, take_shares

DB_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set")

A, B = 900_000_000_000_000_001, 900_000_000_000_000_002
GUILD = 900_000_000_000_000_003


@pytest.fixture
async def pool():
    p = await db.connect(DB_URL, 2, 30)
    await db.migrate(p)
    for table in ("users", "inventory", "user_shares", "cooldowns"):
        await p.execute(f"DELETE FROM economy.{table} WHERE user_id = ANY($1)", [A, B])
    yield p
    await p.close()


async def wallet(pool, user):
    return await pool.fetchval("SELECT wallet FROM economy.users WHERE user_id = $1", user)


async def test_spending_never_goes_negative(pool):
    await ensure_account(pool, A)
    await pool.execute("UPDATE economy.users SET wallet = 1000 WHERE user_id = $1", A)
    results = await asyncio.gather(*(remove_currency(pool, A, 100) for _ in range(50)))
    assert results.count(True) == 10
    assert await wallet(pool, A) == 0


async def test_transfers_never_create_or_lose_money(pool):
    for user in (A, B):
        await ensure_account(pool, user)
        await pool.execute("UPDATE economy.users SET wallet = 500 WHERE user_id = $1", user)

    async def pay(src, dst, amount):  # what `pay` does: transfer() in one transaction
        async with pool.acquire() as conn, conn.transaction():
            await transfer(conn, src, dst, amount)

    await asyncio.gather(*(pay(A, B, 30) if i % 2 else pay(B, A, 45) for i in range(40)))
    a, b = await wallet(pool, A), await wallet(pool, B)
    assert a + b == 1000 and a >= 0 and b >= 0


async def test_an_item_cannot_be_used_twice(pool):
    await add_to_inventory(pool, A, "fishing_rod", 5)
    results = await asyncio.gather(
        *(remove_from_inventory(pool, A, "fishing_rod") for _ in range(20))
    )
    assert results.count(True) == 5
    left = await pool.fetchval(
        "SELECT quantity FROM economy.inventory WHERE user_id = $1 AND item_id = 'fishing_rod'", A
    )
    assert left is None  # the row is gone once used up


async def test_shares_cannot_be_sold_twice_or_lost_on_buy(pool):
    async with pool.acquire() as conn:
        await add_shares(conn, A, GUILD, 10, 100)

    async def sell():
        async with pool.acquire() as conn, conn.transaction():
            return await take_shares(conn, A, GUILD, 1)

    assert (await asyncio.gather(*(sell() for _ in range(25)))).count(True) == 10

    async def buy(price):
        async with pool.acquire() as conn, conn.transaction():
            await add_shares(conn, A, GUILD, 1, price)

    await asyncio.gather(*(buy(100 + i) for i in range(20)))
    row = await pool.fetchrow(
        "SELECT shares, avg_price FROM economy.user_shares WHERE user_id = $1 AND guild_id = $2",
        A,
        GUILD,
    )
    assert row["shares"] == 20
    assert 100 <= float(row["avg_price"]) <= 119


async def test_a_daily_claim_pays_once(pool):
    results = await asyncio.gather(*(claim_cooldown(pool, A, "dividend") for _ in range(20)))
    assert results.count(None) == 1  # one claim went through; the rest got the time left
    assert all(r is None or r > 0 for r in results)


async def test_xp_is_never_lost(pool):
    await ensure_account(pool, A)
    await asyncio.gather(*(add_xp(pool, A, 10) for _ in range(50)))
    assert await pool.fetchval("SELECT xp FROM economy.users WHERE user_id = $1", A) == 500


async def test_family_links_are_rechecked_when_made(pool):
    """Adoption and marriage check their rules, then wait up to 2 minutes for a yes;
    the rules are checked again under a lock when the link is made."""
    from types import SimpleNamespace

    from cogs.family import helpers as fh

    bot = SimpleNamespace(db=pool)
    p1, p2, child = A, B, 900_000_000_000_000_009
    await pool.execute(
        "DELETE FROM family.parentage WHERE guild_id = $1 OR parent_id = ANY($2)",
        GUILD,
        [p1, p2, child],
    )
    await pool.execute("DELETE FROM family.partnerships WHERE guild_id = $1", GUILD)
    # two parents accept-adopting the same child at once: exactly one wins
    results = await asyncio.gather(
        *(fh.add_parentage(bot, p, child, GUILD) for p in (p1, p2, p1, p2))
    )
    assert results.count(True) == 1
    parent = await fh.get_parent(bot, child, GUILD)
    # the child adopting its own parent would make a loop
    assert await fh.add_parentage(bot, child, parent, GUILD) is False
    # the partner cap holds even when proposals are accepted together
    assert (
        await asyncio.gather(
            *(fh.add_partnership(bot, p1, x, GUILD, max_partners=1) for x in (p2, child))
        )
    ).count(True) == 1


async def test_family_links_dont_stall_a_small_pool(pool):
    """The re-checks run on the locked transaction's own connection. Borrowing a second
    connection while holding one stalled the pool once every connection was waiting."""
    from types import SimpleNamespace

    from cogs.family import helpers as fh

    small = await db.connect(DB_URL, 1, 2)
    try:
        bot = SimpleNamespace(db=small)
        await small.execute("DELETE FROM family.partnerships WHERE guild_id = $1", GUILD + 1)
        people = [900_000_000_000_000_100 + i for i in range(20)]
        pairs = zip(people[::2], people[1::2], strict=True)
        done = await asyncio.wait_for(
            asyncio.gather(*(fh.add_partnership(bot, a, b, GUILD + 1) for a, b in pairs)),
            timeout=10,
        )
        assert all(done)
    finally:
        await small.close()
