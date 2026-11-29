import os
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import discord
import pytest
from discord.ext import commands

from bot import db
from bot.checks import check_hierarchy
from bot.errors import UserError
from bot.utils import human_duration, parse_duration
from cogs.moderation import cases


def test_parse_duration():
    assert parse_duration("10m") == timedelta(minutes=10)
    assert parse_duration("1d2h") == timedelta(days=1, hours=2)
    assert parse_duration("1 week, 2 days") == timedelta(days=9)
    assert parse_duration("90s") == timedelta(seconds=90)
    for bad in ("", "spam", "10", "1mo", "5 minutes please"):
        with pytest.raises(commands.BadArgument):
            parse_duration(bad)
    assert human_duration(timedelta(days=1, minutes=5)) == "1d 5m"


def member(id_: int, top: int):
    m = MagicMock(spec=discord.Member)
    m.id, m.top_role = id_, top
    return m


def ctx_for(author_top: int, bot_top: int, owner_id: int = 1):
    me = member(99, bot_top)
    return SimpleNamespace(
        command=SimpleNamespace(name="ban"),
        guild=SimpleNamespace(owner_id=owner_id, me=me),
        author=member(2, author_top),
        bot=SimpleNamespace(user=me),
    )


def test_hierarchy():
    ctx = ctx_for(author_top=10, bot_top=20)
    check_hierarchy(ctx, member(3, 5))  # below both: allowed
    check_hierarchy(ctx, SimpleNamespace(id=4))  # not in the server: allowed
    for target, msg in [
        (member(1, 0), "server owner"),
        (member(2, 10), "yourself"),
        (member(99, 20), "myself"),
        (member(3, 10), "equal to or above yours"),
        (member(3, 15), "equal to or above yours"),
    ]:
        with pytest.raises(UserError, match=msg):
            check_hierarchy(ctx, target)
    # Author above, bot not: refused for the bot's sake.
    with pytest.raises(UserError, match="above mine"):
        check_hierarchy(ctx_for(author_top=30, bot_top=20), member(3, 25))
    # The owner outranks everyone, but the bot's role still limits.
    owner_ctx = ctx_for(author_top=0, bot_top=20, owner_id=2)
    check_hierarchy(owner_ctx, member(3, 15))


DB_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set")
async def test_cases():
    pool = await db.connect(DB_URL, 1, 2)
    try:
        await db.migrate(pool)
        await pool.execute("DELETE FROM cases WHERE guild_id IN (1, 2)")
        past = discord.utils.utcnow() - timedelta(minutes=1)

        a = await cases.create(pool, 1, "ban", 10, 5, "spam", past)
        b = await cases.create(pool, 1, "warn", 10, 5, None)
        c = await cases.create(pool, 2, "warn", 10, 5, None)
        assert (a["case_id"], b["case_id"], c["case_id"]) == (1, 2, 1)  # numbered per server

        assert [r["case_id"] for r in await cases.due(pool, "ban") if r["guild_id"] == 1] == [1]
        assert await cases.deactivate(pool, 1, 10, "ban") == 1
        assert not [r for r in await cases.due(pool, "ban") if r["guild_id"] == 1]

        assert await cases.set_reason(pool, 1, 2, "edited")
        assert not await cases.set_reason(pool, 1, 99, "nope")
        rows = await cases.for_target(pool, 1, 10)
        assert [r["case_id"] for r in rows] == [2, 1]
        assert rows[0]["reason"] == "edited"
        assert len(await cases.for_target(pool, 1, 10, "warn", active_only=True)) == 1
        assert "Case #2" in cases.embed(rows[0]).title
    finally:
        await pool.close()


async def test_user_url_fetches_block_internal_addresses():
    import aiohttp

    from bot import net

    async with net.public_session() as session:
        for url in (
            "http://127.0.0.1:7777/healthz",  # squall
            "http://169.254.169.254/latest/meta-data/",  # cloud metadata
            "http://[::1]/",
            "http://localhost:5432/",  # resolves to loopback
        ):
            with pytest.raises(net.BlockedAddress):
                async with session.get(url) as r:
                    await r.read()
        with pytest.raises(aiohttp.ClientError):
            await session.get("file:///etc/passwd")


def test_role_copy_cannot_grant_more_than_author_has():
    from cogs.modtools.compat import RoleAssignmentError, granted_permissions

    author = SimpleNamespace(id=2, guild_permissions=discord.Permissions(manage_roles=True))
    ctx = SimpleNamespace(author=author, guild=SimpleNamespace(owner_id=1))
    weak = SimpleNamespace(permissions=discord.Permissions(manage_roles=True), mention="@weak")
    admin = SimpleNamespace(permissions=discord.Permissions(administrator=True), mention="@admin")
    assert granted_permissions(ctx, weak) == weak.permissions
    with pytest.raises(RoleAssignmentError):
        granted_permissions(ctx, admin)
    ctx.guild.owner_id = 2  # the owner may copy anything
    assert granted_permissions(ctx, admin) == admin.permissions
