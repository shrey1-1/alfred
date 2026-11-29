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
    from bot.slug.compat import RoleAssignmentError, granted_permissions

    author = SimpleNamespace(id=2, guild_permissions=discord.Permissions(manage_roles=True))
    ctx = SimpleNamespace(author=author, guild=SimpleNamespace(owner_id=1))
    weak = SimpleNamespace(permissions=discord.Permissions(manage_roles=True), mention="@weak")
    admin = SimpleNamespace(permissions=discord.Permissions(administrator=True), mention="@admin")
    assert granted_permissions(ctx, weak) == weak.permissions
    with pytest.raises(RoleAssignmentError):
        granted_permissions(ctx, admin)
    ctx.guild.owner_id = 2  # the owner may copy anything
    assert granted_permissions(ctx, admin) == admin.permissions


@pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set")
async def test_appeals_one_per_case_and_decided_once():
    pool = await db.connect(DB_URL, 1, 2)
    try:
        await db.migrate(pool)
        await pool.execute("DELETE FROM appeals WHERE guild_id = 3")
        insert = (
            "INSERT INTO appeals (guild_id, case_id, user_id, text) VALUES (3, 1, 10, 'sorry')"
            " ON CONFLICT (guild_id, case_id) DO NOTHING RETURNING id"
        )
        appeal_id = await pool.fetchval(insert)
        assert appeal_id is not None
        assert await pool.fetchval(insert) is None  # second appeal for the same case refused

        claim = (
            "UPDATE appeals SET status = $3, decided_by = 5, decided_at = now()"
            " WHERE id = $1 AND guild_id = $2 AND status = 'open' RETURNING id"
        )
        assert await pool.fetchval(claim, appeal_id, 99, "accepted") is None  # other server
        assert await pool.fetchval(claim, appeal_id, 3, "accepted") == appeal_id
        assert await pool.fetchval(claim, appeal_id, 3, "denied") is None  # already decided
    finally:
        await pool.close()


async def test_convert_image_turns_webp_into_png():
    import io

    from PIL import Image

    from bot.slug.compat import UserError, convert_image

    src = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(src, format="WEBP")
    png = await convert_image(src.getvalue(), "png")
    assert png.startswith(b"\x89PNG")
    with pytest.raises(UserError):
        await convert_image(b"<svg/>", "png")


def test_invite_total_matches_slug():
    from bot.slug.compat import invite_total

    assert invite_total(None) == 0
    assert invite_total({"regular": 5, "bonus": 2, "rejoins": 1, "leaves": 3}) == 5
    assert (
        invite_total({"regular": 0, "bonus": 0, "rejoins": 0, "leaves": 4}) == 0
    )  # never negative


@pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set")
async def test_tempjail_release_restores_roles():
    from unittest.mock import AsyncMock

    from cogs.modtools.listeners import ListenersMixin

    pool = await db.connect(DB_URL, 1, 2)
    try:
        await db.migrate(pool)
        g, u = 77, 500
        for table in ("mod.tempjail", "mod.jail_roles", "mod.jail_config"):
            await pool.execute(f"DELETE FROM {table} WHERE guild_id = $1", g)
        await pool.execute("INSERT INTO mod.jail_config (guild_id, role_id) VALUES ($1, 900)", g)
        await pool.execute(
            "INSERT INTO mod.jail_roles (guild_id, user_id, roles) VALUES ($1, $2, $3)",
            g,
            u,
            [901, 902],
        )
        past = discord.utils.utcnow() - timedelta(minutes=1)
        await pool.execute(
            "INSERT INTO mod.tempjail (guild_id, user_id, moderator_id, reason, expires_at)"
            " VALUES ($1, $2, 1, 'test', $3)",
            g, u, past,
        )  # fmt: skip

        def role(rid):
            return SimpleNamespace(id=rid, is_assignable=lambda: True)

        jail, r1, r2 = role(900), role(901), role(902)
        member = SimpleNamespace(
            id=u, roles=[jail], add_roles=AsyncMock(), remove_roles=AsyncMock()
        )
        guild = SimpleNamespace(
            id=g,
            get_member=lambda _id: member,
            get_role={900: jail, 901: r1, 902: r2}.get,
        )
        fake = SimpleNamespace(
            bot=SimpleNamespace(db=pool, get_guild=lambda _id: guild),
            _announce_tempjail_release=AsyncMock(),
        )
        record = await pool.fetchrow("SELECT * FROM mod.tempjail WHERE guild_id = $1", g)
        await ListenersMixin._release_tempjail(fake, record)

        member.remove_roles.assert_awaited_once()  # jail role taken off
        assert {r.id for r in member.add_roles.await_args.args} == {901, 902}  # old roles back
        fake._announce_tempjail_release.assert_awaited_once()
        assert not await pool.fetchval("SELECT 1 FROM mod.jail_roles WHERE guild_id = $1", g)
    finally:
        await pool.close()
