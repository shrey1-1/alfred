# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional

import discord
from contextlib import suppress

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin
from cogs.economy.modules.reputation.main import bump_rep
from bot.slug.compat import tr, resolve_locale


ARREST_REWARD_DEFAULT = 1000
ARREST_JAIL_MINUTES = 30
ARREST_BAIL = 5_000
ARREST_PAIR_COOLDOWN_S = 6 * 3600
ARREST_REWARD_BY_WANTED = {
    1: 200,
    2: 500,
    3: 1_000,
    4: 2_000,
    5: 4_000,
}


async def publish_police_alert(
    bot,
    guild: discord.Guild,
    suspect: discord.Member,
    crime: str,
    extra: str = "",
) -> None:
    """Publish a crime alert to the configured police channel."""
    cfg = await bot.db.fetchrow(
        "SELECT alert_channel_id FROM economy.police_config WHERE guild_id = $1",
        guild.id,
    )
    if not cfg or not cfg["alert_channel_id"]:
        return
    channel = guild.get_channel(cfg["alert_channel_id"])
    if not isinstance(channel, discord.TextChannel):
        return

    officers = await bot.db.fetch(
        "SELECT user_id FROM economy.police WHERE guild_id = $1",
        guild.id,
    )
    if not officers:
        return

    mentions = " ".join(f"<@{r['user_id']}>" for r in officers)
    locale = await resolve_locale(bot, guild_id=guild.id)
    em = Embed(color=COLORS.DENY)
    em.set_author(
        name=await tr("cogs.eco.police.alert_title", locale=locale, crime=crime.title()),
        icon_url=getattr(suspect.display_avatar, "url", None),
    )
    em.description = await tr(
        "cogs.eco.police.alert_desc",
        locale=locale,
        suspect_mention=suspect.mention,
        suspect_id=suspect.id,
        crime=crime,
        extra=extra,
    )
    em.timestamp = discord.utils.utcnow()
    with suppress(discord.HTTPException):
        await channel.send(content=mentions, embed=em)


class PoliceMixin(BaseEcoMixin):
    @group(
        name="police",
        description="Police force commands.",
        invoke_without_command=True,
    )
    async def police(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @police.command(
        name="join",
        description="Join the server police force.",
    )
    async def police_join(self, ctx: Context) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO economy.police (guild_id, user_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id, user_id) DO NOTHING
            """,
            ctx.guild.id,
            ctx.author.id,
        )
        await ctx.approve(await ctx.tr("cogs.eco.police_join.success"))

    @police.command(
        name="leave",
        description="Leave the server police force.",
    )
    async def police_leave(self, ctx: Context) -> None:
        await self.bot.db.execute(
            "DELETE FROM economy.police WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        await ctx.approve(await ctx.tr("cogs.eco.police_leave.success"))

    @police.command(
        name="list",
        description="List active officers in this server.",
    )
    async def police_list(self, ctx: Context) -> None:
        rows = await self.bot.db.fetch(
            """
            SELECT user_id, arrests FROM economy.police
            WHERE guild_id = $1 ORDER BY arrests DESC, joined_at ASC
            """,
            ctx.guild.id,
        )
        if not rows:
            return await ctx.warn(
                await ctx.tr("cogs.eco.police_list.none", prefix=ctx.clean_prefix)
            )
        lines = [
            f"`{i}.` <@{r['user_id']}> — **{r['arrests']:,}** arrests"
            for i, r in enumerate(rows, 1)
        ]
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await ctx.tr("cogs.eco.police_list.title", guild_name=ctx.guild.name),
            icon_url=getattr(ctx.guild.icon, "url", None),
        )
        em.description = "\n".join(lines)
        await ctx.send(embed=em)

    @police.command(
        name="channel",
        description="Set the police alert channel (manage server only).",
        brief="#police-radio",
    )
    @FakePerms("manage_guild")
    async def police_channel(self, ctx: Context, channel: discord.TextChannel) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO economy.police_config (guild_id, alert_channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET alert_channel_id = EXCLUDED.alert_channel_id
            """,
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(
            await ctx.tr("cogs.eco.police_channel.success", channel_mention=channel.mention)
        )

    @police.command(
        name="arrest",
        description="Arrest a suspect with an outstanding crime alert.",
        brief="@suspect",
    )
    async def police_arrest(self, ctx: Context, suspect: discord.Member) -> None:
        if suspect.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.police_arrest.not_self"))
        is_officer = await self.bot.db.fetchval(
            "SELECT 1 FROM economy.police WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        if not is_officer:
            return await ctx.warn(
                await ctx.tr("cogs.eco.police_arrest.not_officer", prefix=ctx.clean_prefix)
            )

        pair_key = f"eco:arrest_cd:{ctx.author.id}:{suspect.id}"
        ttl = await self.bot.redis.ttl(pair_key)
        if ttl and ttl > 0:
            mins, secs = divmod(int(ttl), 60)
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.police_arrest.on_cooldown",
                    suspect_mention=suspect.mention,
                    mins=mins,
                    secs=secs,
                )
            )

        wanted = await self.bot.db.fetchval(
            "SELECT wanted_level FROM economy.users WHERE user_id = $1",
            suspect.id,
        )
        if not wanted or wanted < 1:
            return await ctx.warn(
                await ctx.tr("cogs.eco.police_arrest.not_wanted", suspect_mention=suspect.mention)
            )

        from cogs.economy.modules.earn.runner import apply_jail

        await apply_jail(
            self.bot.db,
            suspect.id,
            minutes=ARREST_JAIL_MINUTES,
            bail=ARREST_BAIL,
            reason=f"Arrested by {ctx.author}",
        )
        await self.bot.db.execute(
            "UPDATE economy.users SET wanted_level = 0, last_clean_at = NOW() WHERE user_id = $1",
            suspect.id,
        )
        cfg = await self.bot.db.fetchrow(
            "SELECT arrest_reward FROM economy.police_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if cfg and cfg["arrest_reward"]:
            reward = int(cfg["arrest_reward"])
        else:
            reward = ARREST_REWARD_BY_WANTED.get(int(wanted), ARREST_REWARD_DEFAULT)
        await add_currency(self.bot.db, ctx.author.id, reward)
        await self.bot.db.execute(
            """
            UPDATE economy.police SET arrests = arrests + 1
            WHERE guild_id = $1 AND user_id = $2
            """,
            ctx.guild.id,
            ctx.author.id,
        )
        await bump_rep(self.bot.db, ctx.author.id, 3)
        await self.bot.redis.set(pair_key, "1", ex=ARREST_PAIR_COOLDOWN_S)
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.police_arrest.success",
                suspect_mention=suspect.mention,
                wanted_level=wanted,
                jail_minutes=ARREST_JAIL_MINUTES,
                bail=f"{ARREST_BAIL:,}",
                reward=f"{reward:,}",
            )
        )
