# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from bot.slug.paginator import Paginator as FullPaginator  # embed fields, file_factory
from cogs.setup.modules._header import *
import asyncio
import io
import os
from contextlib import suppress
from typing import Literal
from bot.slug.compat import log, role_grant_problem
from cogs.setup.leveling.rewards import apply_reward_roles
from bot.render import RenderSession, fetch_image, rank_card


class LevelMixin(MixinMeta):
    @commands.group(
        name="level",
        aliases=["lvl", "levels"],
        invoke_without_command=True,
        description="View your level and XP progress.",
        brief="@wanderer",
    )
    async def level(self, ctx: Context, *, member: Optional[discord.Member] = None):
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("config.level.guild_only"))

        if not await ctx.bot.db.fetchval(
            "SELECT status FROM level.config WHERE guild_id=$1", ctx.guild.id
        ):
            return await ctx.warn(await ctx.tr("config.level.not_enabled"))

        member = member or ctx.author

        async with ctx.typing():
            # Drawn here (bot/render.py); slug fetched the card from its render API.
            row = await self.bot.db.fetchrow(
                "SELECT xp, level, total_xp FROM level.member WHERE guild_id=$1 AND user_id=$2",
                ctx.guild.id,
                member.id,
            )
            if not row or not row["total_xp"]:
                return await ctx.warn(await ctx.tr("config.level.no_data"))
            multiplier = await self.bot.db.fetchval(
                "SELECT formula_multiplier FROM level.config WHERE guild_id=$1", ctx.guild.id
            )
            rank = await self.bot.db.fetchval(
                "SELECT COUNT(*) + 1 FROM level.member WHERE guild_id=$1 AND total_xp > $2",
                ctx.guild.id,
                row["total_xp"],
            )
            needed = required_xp(row["level"] + 1, float(multiplier or 1))
            avatar = await fetch_image(member.display_avatar.with_size(256).url)
            data = await asyncio.to_thread(
                rank_card,
                member.display_name,
                f"@{member.name}",
                avatar,
                row["level"],
                row["xp"],
                needed,
                rank,
                row["total_xp"],
            )
            return await ctx.send(file=discord.File(io.BytesIO(data), filename="rank.png"))

    @level.command(
        name="enable",
        description="Enable the leveling system for this server.",
    )
    @FakePerms("manage_guild")
    async def level_enable(self, ctx: Context):
        await self.bot.db.execute(
            """INSERT INTO level.config (guild_id, status) VALUES ($1, TRUE) ON CONFLICT (guild_id) DO UPDATE SET status = TRUE, updated_at = NOW()""",
            ctx.guild.id,
        )
        return await ctx.approve(await ctx.tr("config.level.enabled"))

    @level.command(
        name="disable",
        description="Disable the leveling system for this server.",
    )
    @FakePerms("manage_guild")
    async def level_disable(self, ctx: Context):
        await self.bot.db.execute(
            """INSERT INTO level.config (guild_id, status) VALUES ($1, FALSE) ON CONFLICT (guild_id) DO UPDATE SET status = FALSE, updated_at = NOW()""",
            ctx.guild.id,
        )
        return await ctx.approve(await ctx.tr("config.level.disabled"))

    @level.command(
        name="toggle",
        aliases=["switch"],
        description="Toggle the leveling system on or off.",
    )
    @FakePerms("manage_guild")
    async def level_toggle(self, ctx: Context):
        status = await self.bot.db.fetchval(
            """INSERT INTO level.config (guild_id, status) VALUES ($1, TRUE) ON CONFLICT (guild_id) DO UPDATE SET status = NOT level.config.status, updated_at = NOW() RETURNING status""",
            ctx.guild.id,
        )
        return await ctx.approve(
            await ctx.tr("config.level.enabled" if status else "config.level.disabled")
        )

    @level.group(
        name="chat",
        aliases=["messages", "text"],
        invoke_without_command=True,
        description="Manage chat XP leveling independently.",
    )
    @FakePerms("manage_guild")
    async def level_chat(self, ctx: Context):
        status = await self.bot.db.fetchval(
            "SELECT status FROM level.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        state = await ctx.tr(
            "config.level.value_enabled" if status else "config.level.value_disabled"
        )
        return await ctx.approve(await ctx.tr("config.level.chat_status", state=state))

    @level_chat.command(
        name="enable",
        description="Enable chat XP leveling for this server.",
    )
    @FakePerms("manage_guild")
    async def level_chat_enable(self, ctx: Context):
        await self.bot.db.execute(
            """INSERT INTO level.config (guild_id, status) VALUES ($1, TRUE)
            ON CONFLICT (guild_id) DO UPDATE
            SET status = TRUE, updated_at = NOW()""",
            ctx.guild.id,
        )
        return await ctx.approve(await ctx.tr("config.level.chat_enabled"))

    @level_chat.command(
        name="disable",
        description="Disable chat XP leveling for this server.",
    )
    @FakePerms("manage_guild")
    async def level_chat_disable(self, ctx: Context):
        await self.bot.db.execute(
            """INSERT INTO level.config (guild_id, status) VALUES ($1, FALSE)
            ON CONFLICT (guild_id) DO UPDATE
            SET status = FALSE, updated_at = NOW()""",
            ctx.guild.id,
        )
        return await ctx.approve(await ctx.tr("config.level.chat_disabled"))

    @level_chat.command(
        name="toggle",
        aliases=["switch"],
        description="Toggle chat XP leveling on or off.",
    )
    @FakePerms("manage_guild")
    async def level_chat_toggle(self, ctx: Context):
        status = await self.bot.db.fetchval(
            """INSERT INTO level.config (guild_id, status) VALUES ($1, TRUE)
            ON CONFLICT (guild_id) DO UPDATE
            SET status = NOT level.config.status, updated_at = NOW()
            RETURNING status""",
            ctx.guild.id,
        )
        key = "config.level.chat_enabled" if status else "config.level.chat_disabled"
        return await ctx.approve(await ctx.tr(key))

    @level.command(
        name="config",
        aliases=["settings", "status"],
        description="View the current leveling configuration.",
    )
    @FakePerms("manage_guild")
    async def level_config(self, ctx: Context):
        row = await self.bot.db.fetchrow(
            "SELECT * FROM level.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row:
            return await ctx.warn(await ctx.tr("config.level.not_configured"))

        ch = (
            ctx.guild.get_channel(row["notification_channel_id"])
            if row["notification_channel_id"]
            else None
        )
        top_role = ctx.guild.get_role(row["top_role_id"]) if row["top_role_id"] else None

        enabled_v = await ctx.tr("config.level.value_enabled")
        disabled_v = await ctx.tr("config.level.value_disabled")
        same_channel = await ctx.tr("config.level.value_same_channel")
        yes = await ctx.tr("config.level.value_yes")
        no = await ctx.tr("config.level.value_no")
        not_set = await ctx.tr("config.level.value_not_set")
        title = await ctx.tr("config.level.config_title")
        embed1 = discord.Embed(title=title, color=ctx.color)
        embed1.add_field(
            name=await ctx.tr("config.level.cfg_status"),
            value=enabled_v if row["status"] else disabled_v,
        )
        embed1.add_field(
            name=await ctx.tr("config.level.cfg_channel"), value=ch.mention if ch else same_channel
        )
        embed1.add_field(
            name=await ctx.tr("config.level.cfg_cooldown"), value=f"{row['cooldown']}s"
        )
        embed1.add_field(
            name=await ctx.tr("config.level.cfg_xp_range"), value=f"{row['xp_min']}–{row['xp_max']}"
        )
        embed1.add_field(
            name=await ctx.tr("config.level.cfg_xp_multi"), value=f"×{row['xp_multiplier']}"
        )
        embed1.add_field(
            name=await ctx.tr("config.level.cfg_formula_multi"),
            value=f"×{row['formula_multiplier']}",
        )
        embed1.add_field(
            name=await ctx.tr("config.level.cfg_booster_multi"),
            value=f"×{row['booster_multiplier']}",
        )
        embed1.add_field(
            name=await ctx.tr("config.level.cfg_stack_roles"),
            value=yes if row["stack_roles"] else no,
        )
        embed1.add_field(
            name=await ctx.tr("config.level.cfg_ignore_cmds"),
            value=yes if row["ignore_commands"] else no,
        )
        embed1.add_field(
            name=await ctx.tr("config.level.cfg_top_role"),
            value=top_role.mention if top_role else not_set,
        )

        v_row = await self.bot.db.fetchrow(
            "SELECT * FROM level.voice_config WHERE guild_id = $1", ctx.guild.id
        )
        embed2 = discord.Embed(title="Voice Leveling Configuration", color=ctx.color)
        if v_row:
            v_ch = (
                ctx.guild.get_channel(v_row["notification_channel_id"])
                if v_row["notification_channel_id"]
                else None
            )
            embed2.add_field(name="Status", value=enabled_v if v_row["enabled"] else disabled_v)
            embed2.add_field(name="Channel", value=v_ch.mention if v_ch else "Default/None")
            embed2.add_field(name="Interval", value=f"{v_row['interval_seconds']}s")
            embed2.add_field(name="XP Per Interval", value=f"{v_row['xp_per_interval']}")
            embed2.add_field(name="Min Members", value=f"{v_row['min_members']}")
            embed2.add_field(name="Ignore AFK", value=yes if v_row["ignore_afk_channel"] else no)
            embed2.add_field(
                name="Ignore Muted", value=yes if v_row.get("ignore_self_mute") else no
            )
            embed2.add_field(
                name="Ignore Deafened", value=yes if v_row.get("ignore_self_deaf") else no
            )
            embed2.add_field(
                name="Ignore Streaming", value=yes if v_row.get("ignore_streaming") else no
            )
            embed2.add_field(name="Merge XP", value=yes if v_row.get("merge_xp") else no)
        else:
            embed2.description = "Voice leveling is not configured for this server."

        return await Paginator(ctx, entries=[embed1, embed2]).start()

    @level.command(
        name="channel",
        description="Set or clear the channel for level-up notifications.",
        brief="#level-ups",
    )
    @FakePerms("manage_guild")
    async def level_channel(self, ctx: Context, *, channel: Optional[discord.TextChannel] = None):
        await self.bot.db.execute(
            """INSERT INTO level.config (guild_id, notification_channel_id) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET notification_channel_id = EXCLUDED.notification_channel_id, updated_at = NOW()""",
            ctx.guild.id,
            channel.id if channel else None,
        )
        if channel:
            msg = await ctx.tr("config.level.channel_set", channel=channel.mention)
        else:
            msg = await ctx.tr("config.level.channel_cleared")
        return await ctx.approve(msg)

    @level.group(
        name="voice",
        description="Configure voice leveling.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def level_voice(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @level_voice.command(
        name="enable",
        description="Enable voice leveling.",
    )
    @FakePerms("manage_guild")
    async def level_voice_enable(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            """INSERT INTO level.voice_config (guild_id, enabled)
               VALUES ($1, TRUE)
               ON CONFLICT (guild_id) DO UPDATE
               SET enabled = TRUE, updated_at = NOW()""",
            ctx.guild.id,
        )
        return await ctx.approve(await ctx.tr("config.level.voice_enabled"))

    @level_voice.command(
        name="disable",
        description="Disable voice leveling.",
    )
    @FakePerms("manage_guild")
    async def level_voice_disable(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            """INSERT INTO level.voice_config (guild_id, enabled)
               VALUES ($1, FALSE)
               ON CONFLICT (guild_id) DO UPDATE
               SET enabled = FALSE, updated_at = NOW()""",
            ctx.guild.id,
        )
        return await ctx.approve(await ctx.tr("config.level.voice_disabled"))

    @level_voice.command(
        name="interval",
        description="Set the voice XP tick interval (seconds).",
        brief="60",
    )
    @FakePerms("manage_guild")
    async def level_voice_interval(
        self,
        ctx: Context,
        seconds: int,
    ):
        if seconds < 10 or seconds > 3600:
            return await ctx.warn(await ctx.tr("config.level.voice_interval_err"))

        await self.bot.db.execute(
            """INSERT INTO level.voice_config (guild_id, interval_seconds)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE
               SET interval_seconds = EXCLUDED.interval_seconds,
                   updated_at = NOW()""",
            ctx.guild.id,
            seconds,
        )
        return await ctx.approve(await ctx.tr("config.level.voice_interval_set", interval=seconds))

    @level_voice.command(
        name="xp",
        description="Set voice XP awarded per interval.",
        brief="3",
    )
    @FakePerms("manage_guild")
    async def level_voice_xp(
        self,
        ctx: Context,
        amount: int,
    ):
        if amount < 0 or amount > 1000:
            return await ctx.warn(await ctx.tr("config.level.voice_xp_err"))

        await self.bot.db.execute(
            """INSERT INTO level.voice_config (guild_id, xp_per_interval)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE
               SET xp_per_interval = EXCLUDED.xp_per_interval,
                   updated_at = NOW()""",
            ctx.guild.id,
            amount,
        )
        return await ctx.approve(await ctx.tr("config.level.voice_xp_set", xp=amount))

    @level_voice.command(
        name="minmembers",
        description="Require N members in a voice channel to earn voice XP.",
        brief="2",
    )
    @FakePerms("manage_guild")
    async def level_voice_minmembers(
        self,
        ctx: Context,
        amount: int,
    ):
        if amount < 1 or amount > 99:
            return await ctx.warn(await ctx.tr("config.level.voice_minmembers_err"))

        await self.bot.db.execute(
            """INSERT INTO level.voice_config (guild_id, min_members)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE
               SET min_members = EXCLUDED.min_members,
                   updated_at = NOW()""",
            ctx.guild.id,
            amount,
        )
        return await ctx.approve(await ctx.tr("config.level.voice_minmembers_set", count=amount))

    @level_voice.command(
        name="afk",
        description="Toggle ignoring the AFK voice channel.",
        brief="on",
    )
    @FakePerms("manage_guild")
    async def level_voice_afk(
        self,
        ctx: Context,
        option: str,
    ):
        enabled = option.lower() in ("on", "enable", "yes", "true")
        await self.bot.db.execute(
            """INSERT INTO level.voice_config (guild_id, ignore_afk_channel)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE
               SET ignore_afk_channel = EXCLUDED.ignore_afk_channel,
                   updated_at = NOW()""",
            ctx.guild.id,
            enabled,
        )
        return await ctx.approve(
            await ctx.tr("config.level.voice_ignore_afk_on")
            if enabled
            else await ctx.tr("config.level.voice_ignore_afk_off")
        )

    @level_voice.command(
        name="muted",
        description="Toggle ignoring self-muted members.",
        brief="off",
    )
    @FakePerms("manage_guild")
    async def level_voice_muted(
        self,
        ctx: Context,
        option: str,
    ):
        enabled = option.lower() in ("on", "enable", "yes", "true")
        await self.bot.db.execute(
            """INSERT INTO level.voice_config (guild_id, ignore_self_mute)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE
               SET ignore_self_mute = EXCLUDED.ignore_self_mute,
                   updated_at = NOW()""",
            ctx.guild.id,
            enabled,
        )
        return await ctx.approve(
            await ctx.tr("config.level.voice_ignore_mute_on")
            if enabled
            else await ctx.tr("config.level.voice_ignore_mute_off")
        )

    @level_voice.command(
        name="deafened",
        description="Toggle ignoring self-deafened members.",
        brief="on",
    )
    @FakePerms("manage_guild")
    async def level_voice_deafened(
        self,
        ctx: Context,
        option: str,
    ):
        enabled = option.lower() in ("on", "enable", "yes", "true")
        await self.bot.db.execute(
            """INSERT INTO level.voice_config (guild_id, ignore_self_deaf)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE
               SET ignore_self_deaf = EXCLUDED.ignore_self_deaf,
                   updated_at = NOW()""",
            ctx.guild.id,
            enabled,
        )
        return await ctx.approve(
            await ctx.tr("config.level.voice_ignore_deaf_on")
            if enabled
            else await ctx.tr("config.level.voice_ignore_deaf_off")
        )

    @level_voice.command(
        name="streaming",
        description="Toggle ignoring streaming members.",
        brief="off",
    )
    @FakePerms("manage_guild")
    async def level_voice_streaming(
        self,
        ctx: Context,
        option: str,
    ):
        enabled = option.lower() in ("on", "enable", "yes", "true")
        await self.bot.db.execute(
            """INSERT INTO level.voice_config (guild_id, ignore_streaming)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE
               SET ignore_streaming = EXCLUDED.ignore_streaming,
                   updated_at = NOW()""",
            ctx.guild.id,
            enabled,
        )
        return await ctx.approve(
            await ctx.tr("config.level.voice_ignore_streaming_on")
            if enabled
            else await ctx.tr("config.level.voice_ignore_streaming_off")
        )

    @level.command(
        name="merge",
        description="Toggle whether Voice XP merges into Text XP or stays separated.",
        brief="on/off",
    )
    @FakePerms("manage_guild")
    async def level_merge(
        self,
        ctx: Context,
        option: str,
    ):
        enabled = option.lower() in ("on", "enable", "yes", "true")
        await self.bot.db.execute(
            """INSERT INTO level.voice_config (guild_id, merge_xp)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE
               SET merge_xp = EXCLUDED.merge_xp,
                   updated_at = NOW()""",
            ctx.guild.id,
            enabled,
        )
        return await ctx.approve(
            await ctx.tr("config.level.voice_merge_on")
            if enabled
            else await ctx.tr("config.level.voice_merge_off")
        )

    @level_voice.command(
        name="channel",
        description="Set or clear the channel for voice level-up notifications.",
        brief="#voice-level-ups",
    )
    @FakePerms("manage_guild")
    async def level_voice_channel(
        self, ctx: Context, *, channel: Optional[discord.TextChannel] = None
    ):
        await self.bot.db.execute(
            """INSERT INTO level.voice_config (guild_id, notification_channel_id)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE
               SET notification_channel_id = EXCLUDED.notification_channel_id,
                   updated_at = NOW()""",
            ctx.guild.id,
            channel.id if channel else None,
        )
        if channel:
            msg = await ctx.tr("config.level.voice_channel_set", channel=channel.mention)
        else:
            msg = await ctx.tr("config.level.voice_channel_cleared")
        return await ctx.approve(msg)

    @level.group(
        name="message",
        description="Configure a custom level-up embed.",
        invoke_without_command=True,
        brief="{embed}$v{description: {user.mention} reached level **{level}**!}",
    )
    @FakePerms("manage_guild")
    async def level_message(self, ctx: Context, *, code: str):
        await self.bot.db.execute(
            """INSERT INTO level.config (guild_id, embed_code) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET embed_code = EXCLUDED.embed_code, updated_at = NOW()""",
            ctx.guild.id,
            code,
        )
        return await ctx.approve(await ctx.tr("config.level.message_set"))

    @level_message.command(name="view", description="Preview the current level-up embed.")
    @FakePerms("manage_guild")
    async def level_message_view(self, ctx: Context):
        val = await self.bot.db.fetchval(
            "SELECT embed_code FROM level.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not val:
            return await ctx.neutral(await ctx.tr("config.level.no_message"))

        data = await LevelData.fetch(self.bot, ctx.guild.id, ctx.author.id)
        rank = (
            await self.bot.db.fetchval(
                """SELECT COUNT(*) + 1 FROM level.member WHERE guild_id = $1 AND total_xp > (SELECT COALESCE(total_xp, 0) FROM level.member WHERE guild_id = $1 AND user_id = $2)""",
                ctx.guild.id,
                ctx.author.id,
            )
            or 1
        )
        cfg = await self.bot.db.fetchrow(
            "SELECT formula_multiplier FROM level.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        multi = float(cfg["formula_multiplier"]) if cfg else 1.0
        req = required_xp(data.next_level, multi)

        extras = {
            "level.new_rank": str(data.level),
            "level.user_xp": str(data.xp),
            "level.total_xp": str(data.total_xp),
            "level.rank": str(rank),
            "level.required_xp": str(req),
            "level.next_rank": str(data.next_level),
            "level": str(data.level),
            "rank": str(rank),
            "xp": str(data.xp),
            "required.xp": str(req),
            "next.level": str(data.next_level),
            "total_xp": str(data.total_xp),
        }

        script = Script(val, [(ctx.author, "target"), (ctx.author, "user")], extras=extras)
        await script.send(ctx)

    @level_message.command(name="reset", description="Reset the custom level-up embed.")
    @FakePerms("manage_guild")
    async def level_message_reset(self, ctx: Context):
        confirm = await ctx.prompt(
            title=await ctx.tr("config.level.reset_message_title"),
            description=await ctx.tr("config.level.reset_message_confirm"),
        )
        if not confirm:
            return

        await self.bot.db.execute(
            "UPDATE level.config SET embed_code = NULL WHERE guild_id = $1",
            ctx.guild.id,
        )
        return await ctx.approve(await ctx.tr("config.level.message_reset"))

    @level_message.command(
        name="test",
        description="Send a test level-up notification using your current data.",
    )
    @FakePerms("manage_guild")
    async def level_message_test(self, ctx: Context):
        val = await self.bot.db.fetchval(
            "SELECT embed_code FROM level.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not val:
            return await ctx.warn(await ctx.tr("config.level.no_message"))

        data = await LevelData.fetch(self.bot, ctx.guild.id, ctx.author.id)
        rank = (
            await self.bot.db.fetchval(
                """SELECT COUNT(*) + 1 FROM level.member WHERE guild_id = $1 AND total_xp > (SELECT COALESCE(total_xp, 0) FROM level.member WHERE guild_id = $1 AND user_id = $2)""",
                ctx.guild.id,
                ctx.author.id,
            )
            or 1
        )
        cfg = await self.bot.db.fetchrow(
            "SELECT formula_multiplier FROM level.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        multi = float(cfg["formula_multiplier"]) if cfg else 1.0
        req = required_xp(data.next_level, multi)

        extras = {
            "level.new_rank": str(data.level),
            "level.user_xp": str(data.xp),
            "level.total_xp": str(data.total_xp),
            "level.rank": str(rank),
            "level.required_xp": str(req),
            "level.next_rank": str(data.next_level),
            "level": str(data.level),
            "rank": str(rank),
            "xp": str(data.xp),
            "required.xp": str(req),
            "next.level": str(data.next_level),
            "total_xp": str(data.total_xp),
        }
        script = Script(val, [(ctx.author, "target"), (ctx.author, "user")], extras=extras)
        await script.send(ctx)

    @level.command(
        name="multiplier",
        aliases=["multi"],
        description="Set the global XP multiplier.",
        brief="1.5",
    )
    @FakePerms("manage_guild")
    async def level_multiplier(self, ctx: Context, multiplier: float):
        if not (0.1 <= multiplier <= 10):
            return await ctx.warn(await ctx.tr("config.level.multiplier_range"))
        await self.bot.db.execute(
            """INSERT INTO level.config (guild_id, xp_multiplier) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET xp_multiplier = EXCLUDED.xp_multiplier, updated_at = NOW()""",
            ctx.guild.id,
            multiplier,
        )
        return await ctx.approve(
            await ctx.tr("config.level.global_multiplier_set", multiplier=multiplier)
        )

    @level.command(
        name="booster",
        description="Set the XP multiplier for server boosters.",
        brief="2",
    )
    @FakePerms("manage_guild")
    async def level_booster(self, ctx: Context, multiplier: float):
        if not (0.1 <= multiplier <= 10):
            return await ctx.warn(await ctx.tr("config.level.multiplier_range"))
        await self.bot.db.execute(
            """INSERT INTO level.config (guild_id, booster_multiplier) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET booster_multiplier = EXCLUDED.booster_multiplier, updated_at = NOW()""",
            ctx.guild.id,
            multiplier,
        )
        return await ctx.approve(
            await ctx.tr("config.level.booster_multiplier_set", multiplier=multiplier)
        )

    @level.group(
        name="rolemultiplier",
        aliases=["rmulti"],
        description="Manage per-role XP multipliers.",
        invoke_without_command=True,
    )
    async def level_rolemultiplier(self, ctx: Context):
        return await ctx.send_help(ctx.command)

    @level_rolemultiplier.command(name="add", brief="@VIP 2")
    @FakePerms("manage_guild")
    async def level_rolemultiplier_add(self, ctx: Context, role: discord.Role, multiplier: float):
        if not (0.1 <= multiplier <= 10):
            return await ctx.warn(await ctx.tr("config.level.multiplier_range"))
        await self.bot.db.execute(
            """INSERT INTO level.role_multiplier (guild_id, role_id, multiplier) VALUES ($1, $2, $3) ON CONFLICT (guild_id, role_id) DO UPDATE SET multiplier = EXCLUDED.multiplier""",
            ctx.guild.id,
            role.id,
            multiplier,
        )
        return await ctx.approve(
            await ctx.tr(
                "config.level.role_multiplier_set", role=role.mention, multiplier=multiplier
            )
        )

    @level_rolemultiplier.command(name="remove", aliases=["rm"], brief="@VIP")
    @FakePerms("manage_guild")
    async def level_rolemultiplier_remove(self, ctx: Context, *, role: discord.Role):
        deleted = await self.bot.db.fetchval(
            "DELETE FROM level.role_multiplier WHERE guild_id=$1 AND role_id=$2 RETURNING role_id",
            ctx.guild.id,
            role.id,
        )
        if not deleted:
            return await ctx.warn(
                await ctx.tr("config.level.role_multiplier_none", role=role.mention)
            )
        return await ctx.approve(
            await ctx.tr("config.level.role_multiplier_removed", role=role.mention)
        )

    @level.command(
        name="multipliers",
        aliases=["multis"],
        description="List all active XP multipliers.",
    )
    @require_leveling()
    async def level_multipliers(self, ctx: Context):
        rows = await self.bot.db.fetch(
            "SELECT role_id, multiplier FROM level.role_multiplier WHERE guild_id=$1 ORDER BY multiplier DESC",
            ctx.guild.id,
        )
        cfg = await self.bot.db.fetchrow(
            "SELECT xp_multiplier, booster_multiplier FROM level.config WHERE guild_id=$1",
            ctx.guild.id,
        )
        if cfg:
            global_lines = [
                await ctx.tr("config.level.multipliers_global", multiplier=cfg["xp_multiplier"]),
                await ctx.tr(
                    "config.level.multipliers_booster", multiplier=cfg["booster_multiplier"]
                ),
            ]
        else:
            global_lines = []

        if not rows and not global_lines:
            return await ctx.warn(await ctx.tr("config.level.multipliers_none"))

        fields = []
        for line in global_lines:
            fields.append({"name": line, "value": "\u200b", "inline": True})
        for row in rows:
            role = ctx.guild.get_role(row["role_id"])
            deleted_role_label = await ctx.tr("config.level.deleted_role")
            name = role.mention if role else f"<{deleted_role_label} {row['role_id']}>"
            fields.append({"name": name, "value": f"×{row['multiplier']}", "inline": True})

        title = await ctx.tr("config.level.multipliers_title")
        embed = discord.Embed(title=title, color=ctx.color)
        paginator = FullPaginator(ctx, entries=fields, embed=embed, per_page=9)
        return await paginator.start()

    @level.group(
        name="ignore",
        description="Manage the XP ignore list.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def level_ignore(self, ctx: Context):
        return await ctx.send_help(ctx.command)

    @level_ignore.command(name="add", brief="#spam")
    @FakePerms("manage_guild")
    async def level_ignore_add(
        self,
        ctx: Context,
        *,
        target: Union[
            discord.TextChannel,
            discord.VoiceChannel,
            discord.StageChannel,
            discord.CategoryChannel,
            discord.Role,
            discord.Member,
        ],
    ):
        target_type = (
            "channel"
            if isinstance(target, discord.abc.GuildChannel)
            else "role"
            if isinstance(target, discord.Role)
            else "user"
        )
        existing = await self.bot.db.fetchval(
            "SELECT 1 FROM level.ignore WHERE guild_id=$1 AND target_id=$2",
            ctx.guild.id,
            target.id,
        )
        if existing:
            return await ctx.warn(
                await ctx.tr("config.level.ignore_already", target=target.mention)
            )
        await self.bot.db.execute(
            "INSERT INTO level.ignore (guild_id, target_id, target_type) VALUES ($1, $2, $3)",
            ctx.guild.id,
            target.id,
            target_type,
        )
        return await ctx.approve(await ctx.tr("config.level.ignore_added", target=target.mention))

    @level_ignore.command(name="remove", aliases=["rm"], brief="#spam")
    @FakePerms("manage_guild")
    async def level_ignore_remove(
        self,
        ctx: Context,
        *,
        target: Union[
            discord.TextChannel,
            discord.VoiceChannel,
            discord.StageChannel,
            discord.CategoryChannel,
            discord.Role,
            discord.Member,
        ],
    ):
        deleted = await self.bot.db.fetchval(
            "DELETE FROM level.ignore WHERE guild_id=$1 AND target_id=$2 RETURNING target_id",
            ctx.guild.id,
            target.id,
        )
        if not deleted:
            return await ctx.warn(
                await ctx.tr("config.level.ignore_not_found", target=target.mention)
            )
        return await ctx.approve(await ctx.tr("config.level.ignore_removed", target=target.mention))

    @level_ignore.command(name="list", aliases=["ls"])
    @FakePerms("manage_guild")
    async def level_ignore_list(self, ctx: Context):
        rows = await self.bot.db.fetch(
            "SELECT target_id, target_type FROM level.ignore WHERE guild_id=$1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.warn(await ctx.tr("config.level.ignore_list_empty"))

        deleted_label = await ctx.tr("config.level.deleted_target")
        fields = []
        for row in rows:
            tid, ttype = row["target_id"], row["target_type"]
            if ttype == "channel":
                obj = ctx.guild.get_channel(tid)
            elif ttype == "role":
                obj = ctx.guild.get_role(tid)
            else:
                obj = ctx.guild.get_member(tid)
            mention = obj.mention if obj else f"<{deleted_label} {ttype} {tid}>"
            fields.append({"name": ttype.capitalize(), "value": mention, "inline": True})

        title = await ctx.tr("config.level.ignore_list_title")
        embed = discord.Embed(title=title, color=ctx.color)
        paginator = FullPaginator(ctx, entries=fields, embed=embed, per_page=9)
        return await paginator.start()

    @level_ignore.command(name="commands", brief="on")
    @FakePerms("manage_guild")
    async def level_ignore_commands(self, ctx: Context, option: str):
        enabled = option.lower() in ("on", "enable", "yes", "true")
        await self.bot.db.execute(
            """INSERT INTO level.config (guild_id, ignore_commands) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET ignore_commands = EXCLUDED.ignore_commands, updated_at = NOW()""",
            ctx.guild.id,
            enabled,
        )
        return await ctx.approve(
            await ctx.tr(
                "config.level.ignore_commands_on" if enabled else "config.level.ignore_commands_off"
            )
        )

    @level.group(
        name="rewards",
        aliases=["role", "roles"],
        description="Manage level reward roles.",
        invoke_without_command=True,
    )
    async def level_rewards(self, ctx: Context):
        if ctx.invoked_subcommand is None:
            return await self.level_rewards_list(ctx)

    @level_rewards.command(name="add", aliases=["create"], brief="5 @Lv5")
    @FakePerms("manage_guild")
    async def level_rewards_add(self, ctx: Context, level: int, *, role: discord.Role):
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(await ctx.tr("config.level.role_too_high"))
        if role.managed:
            return await ctx.warn(await ctx.tr("config.level.role_managed"))
        if problem := role_grant_problem(role, ctx.author):  # given out automatically
            return await ctx.warn(await ctx.tr(problem, role=role.mention))
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )
        existing = await self.bot.db.fetchval(
            "SELECT 1 FROM level.role WHERE guild_id=$1 AND role_id=$2",
            ctx.guild.id,
            role.id,
        )
        if existing:
            return await ctx.warn(await ctx.tr("config.level.reward_exists", role=role.mention))
        await self.bot.db.execute(
            "INSERT INTO level.role (guild_id, role_id, level) VALUES ($1, $2, $3)",
            ctx.guild.id,
            role.id,
            level,
        )
        return await ctx.approve(
            await ctx.tr("config.level.reward_added", role=role.mention, level=level)
        )

    @level_rewards.command(name="remove", aliases=["delete", "rm"], brief="@Lv5")
    @FakePerms("manage_guild")
    async def level_rewards_remove(self, ctx: Context, *, role: discord.Role):
        lvl = await self.bot.db.fetchval(
            "DELETE FROM level.role WHERE guild_id=$1 AND role_id=$2 RETURNING level",
            ctx.guild.id,
            role.id,
        )
        if lvl is None:
            return await ctx.warn(await ctx.tr("config.level.reward_not_found", role=role.mention))
        return await ctx.approve(
            await ctx.tr("config.level.reward_removed", role=role.mention, level=lvl)
        )

    @level_rewards.command(
        name="sticky",
        description="Keep a specific reward role once earned, even with stacking off.",
        brief="@Lv15 on",
    )
    @FakePerms("manage_guild")
    async def level_rewards_sticky(
        self,
        ctx: Context,
        role: discord.Role,
        toggle: bool,
    ):
        updated = await self.bot.db.fetchval(
            "UPDATE level.role SET sticky = $3 WHERE guild_id=$1 AND role_id=$2 RETURNING role_id",
            ctx.guild.id,
            role.id,
            toggle,
        )
        if updated is None:
            return await ctx.warn(await ctx.tr("config.level.reward_not_found", role=role.mention))
        return await ctx.approve(
            await ctx.tr(
                "config.level.reward_sticky_on" if toggle else "config.level.reward_sticky_off",
                role=role.mention,
            )
        )

    @level_rewards.command(name="list", aliases=["ls"])
    async def level_rewards_list(self, ctx: Context):
        rows = await self.bot.db.fetch(
            "SELECT role_id, level, sticky FROM level.role WHERE guild_id=$1 ORDER BY level ASC",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.warn(await ctx.tr("config.level.rewards_empty"))

        data = await LevelData.fetch(self.bot, ctx.guild.id, ctx.author.id)
        cfg = await self.bot.db.fetchrow(
            "SELECT formula_multiplier FROM level.config WHERE guild_id=$1", ctx.guild.id
        )
        multi = float(cfg["formula_multiplier"]) if cfg else 1.0

        unlocked_label = await ctx.tr("config.level.reward_unlocked")
        fields = []
        for row in rows:
            role = ctx.guild.get_role(row["role_id"])
            if not role:
                continue
            lvl = row["level"]
            if lvl <= data.level:
                status = unlocked_label
            else:
                remaining = required_xp(lvl, multi) - data.total_xp
                status = await ctx.tr("config.level.reward_need_xp", xp=f"{max(remaining, 0):,}")
            sticky_suffix = " 📌" if row["sticky"] else ""
            fields.append(
                {
                    "name": await ctx.tr("config.level.reward_level_label", level=f"{lvl:,}")
                    + sticky_suffix,
                    "value": f"{status}\n> {role.mention}",
                    "inline": True,
                }
            )

        title = await ctx.tr("config.level.rewards_title")
        embed = discord.Embed(title=title, color=ctx.color)
        paginator = FullPaginator(ctx, entries=fields, embed=embed, per_page=6)
        return await paginator.start()

    @level_rewards.command(name="stack", brief="on")
    @FakePerms("manage_guild")
    async def level_rewards_stack(self, ctx: Context, option: Optional[str] = None):
        if option is None:
            status = await self.bot.db.fetchval(
                """INSERT INTO level.config (guild_id, stack_roles) VALUES ($1, TRUE) ON CONFLICT (guild_id) DO UPDATE SET stack_roles = NOT level.config.stack_roles, updated_at = NOW() RETURNING stack_roles""",
                ctx.guild.id,
            )
        else:
            status = option.lower() in ("on", "enable", "yes", "true")
            await self.bot.db.execute(
                """INSERT INTO level.config (guild_id, stack_roles) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET stack_roles = EXCLUDED.stack_roles, updated_at = NOW()""",
                ctx.guild.id,
                status,
            )
        return await ctx.approve(
            await ctx.tr("config.level.stack_on" if status else "config.level.stack_off")
        )

    @level_rewards.command(name="reset", description="Reset all level reward roles.")
    @FakePerms("manage_guild")
    async def level_rewards_reset(self, ctx: Context):
        title = await ctx.tr("config.level.rewards_reset_title")
        desc = await ctx.tr("config.level.rewards_reset_confirm")
        if not await ctx.prompt(title=title, description=desc, user=ctx.author):
            return await ctx.neutral(await ctx.tr("config.level.rewards_reset_cancelled"))
        await self.bot.db.execute("DELETE FROM level.role WHERE guild_id=$1", ctx.guild.id)
        return await ctx.approve(await ctx.tr("config.level.rewards_reset"))

    @level_rewards.command(
        name="sync",
        description="Give all members the roles they've earned based on their current level.",
    )
    @FakePerms("manage_guild")
    async def level_rewards_sync(self, ctx: Context) -> None:
        rewards = await self.bot.db.fetch(
            "SELECT role_id, level FROM level.role WHERE guild_id=$1 ORDER BY level ASC",
            ctx.guild.id,
        )
        if not rewards:
            return await ctx.warn(await ctx.tr("config.level.rewards_sync_none"))

        cfg = await self.bot.db.fetchrow(
            "SELECT stack_roles FROM level.config WHERE guild_id=$1", ctx.guild.id
        )
        stack = bool(cfg["stack_roles"]) if cfg and cfg["stack_roles"] is not None else False

        records = await self.bot.db.fetch(
            "SELECT user_id, level FROM level.member WHERE guild_id=$1",
            ctx.guild.id,
        )
        level_map = {r["user_id"]: r["level"] for r in records}

        all_members = (
            list(ctx.guild.members) if ctx.guild.chunked else await ctx.guild.chunk(cache=False)
        )

        pending = await ctx.neutral("Syncing level reward roles…")

        updated = 0
        for member in all_members:
            if member.bot:
                continue
            member_level = level_map.get(member.id, 0)
            earned = [r for r in rewards if r["level"] <= member_level]
            if not earned:
                continue

            if stack:
                to_add = [
                    role
                    for r in earned
                    if (role := ctx.guild.get_role(r["role_id"]))
                    and role not in member.roles
                    and not role_grant_problem(role, None)
                ]
                if to_add:
                    with suppress(discord.HTTPException):
                        await member.add_roles(*to_add, reason="Level reward sync")
                    updated += 1
            else:
                top = earned[-1]
                top_role = ctx.guild.get_role(top["role_id"])
                old_roles = [
                    role
                    for r in rewards
                    if r["level"] != top["level"]
                    and (role := ctx.guild.get_role(r["role_id"]))
                    and role in member.roles
                ]
                changed = False
                if old_roles:
                    with suppress(discord.HTTPException):
                        await member.remove_roles(*old_roles, reason="Level reward sync")
                    changed = True
                if (
                    top_role
                    and top_role not in member.roles
                    and not role_grant_problem(top_role, None)
                ):
                    with suppress(discord.HTTPException):
                        await member.add_roles(top_role, reason="Level reward sync")
                    changed = True
                if changed:
                    updated += 1

        with suppress(discord.HTTPException):
            await pending.delete()

        return await ctx.approve(await ctx.tr("config.level.rewards_sync_done", count=updated))

    async def _reward_role_ids(self, guild_id: int) -> set[int]:
        role_ids: set[int] = set()
        for table in ("level.role", "level.voice_role"):
            with suppress(Exception):
                rows = await self.bot.db.fetch(
                    f"SELECT role_id FROM {table} WHERE guild_id=$1",
                    guild_id,
                )
                role_ids.update(row["role_id"] for row in rows)
        top_role_id = await self.bot.db.fetchval(
            "SELECT top_role_id FROM level.config WHERE guild_id=$1",
            guild_id,
        )
        if top_role_id:
            role_ids.add(top_role_id)
        return role_ids

    async def _strip_reward_roles(
        self,
        member: discord.Member,
        role_ids: set[int],
    ) -> bool:
        to_remove = [r for r in member.roles if r.id in role_ids and r.is_assignable()]
        if not to_remove:
            return False
        with suppress(discord.HTTPException):
            await member.remove_roles(*to_remove, reason="Level reset")
            return True
        return False

    @level.command(
        name="reset",
        aliases=["wipe"],
        brief="@user",
        description="Reset levels for one member, or for the entire server when no member is given.",
    )
    @FakePerms("manage_guild")
    async def level_reset(
        self, ctx: Context, *, target: Optional[Union[discord.Member, str]] = None
    ):
        member: Optional[discord.Member] = None
        if isinstance(target, discord.Member):
            member = target
        elif isinstance(target, str):
            if target.strip().lower() not in ("all", "server", "everyone"):
                return await ctx.warn(
                    await ctx.tr("config.level.reset_unknown_member", target=target[:100])
                )

        if member is not None:
            title = await ctx.tr("config.level.reset_member_title")
            desc = await ctx.tr("config.level.reset_member_confirm", member=member.display_name)
            if not await ctx.prompt(title=title, description=desc, user=ctx.author):
                return await ctx.neutral(await ctx.tr("config.level.reset_member_cancelled"))

            await self.bot.db.execute(
                """UPDATE level.member
                   SET xp=0, level=0, total_xp=0,
                       voice_xp=0, voice_level=0, voice_total_xp=0,
                       updated_at=NOW()
                   WHERE guild_id=$1 AND user_id=$2""",
                ctx.guild.id,
                member.id,
            )
            await self.bot.db.execute(
                "DELETE FROM level.voice_active WHERE guild_id=$1 AND user_id=$2",
                ctx.guild.id,
                member.id,
            )
            await self.bot.db.execute(  # Alfred: /user XP history
                "DELETE FROM level.history WHERE guild_id=$1 AND user_id=$2",
                ctx.guild.id,
                member.id,
            )
            role_ids = await self._reward_role_ids(ctx.guild.id)
            if role_ids:
                await self._strip_reward_roles(member, role_ids)

            return await ctx.approve(
                await ctx.tr("config.level.reset_member", member=member.display_name)
            )

        title = await ctx.tr("config.level.reset_server_title")
        desc = await ctx.tr("config.level.reset_server_confirm")
        if not await ctx.prompt(title=title, description=desc, user=ctx.author):
            return await ctx.neutral(await ctx.tr("config.level.reset_server_cancelled"))

        pending = await ctx.neutral(await ctx.tr("config.level.reset_server_working"))

        wiped = await self.bot.db.fetchval(
            "WITH d AS (DELETE FROM level.member WHERE guild_id=$1 RETURNING 1) SELECT COUNT(*) FROM d",
            ctx.guild.id,
        )
        await self.bot.db.execute(
            "DELETE FROM level.voice_active WHERE guild_id=$1",
            ctx.guild.id,
        )
        await self.bot.db.execute(  # Alfred: /user XP history
            "DELETE FROM level.history WHERE guild_id=$1",
            ctx.guild.id,
        )

        stripped = 0
        role_ids = await self._reward_role_ids(ctx.guild.id)
        if role_ids:
            if ctx.guild.chunked:
                all_members = list(ctx.guild.members)
            else:
                try:
                    all_members = await ctx.guild.chunk(cache=False)
                except Exception:
                    all_members = list(ctx.guild.members)
            for guild_member in all_members:
                if guild_member.bot:
                    continue
                if await self._strip_reward_roles(guild_member, role_ids):
                    stripped += 1

        with suppress(discord.HTTPException):
            await pending.delete()

        return await ctx.approve(
            await ctx.tr(
                "config.level.reset_server",
                members=f"{wiped or 0:,}",
                roles=f"{stripped:,}",
            )
        )

    @level.command(
        name="set",
        brief="@user 10 voice",
        description="Set a member's level directly and grant the matching rewards.",
    )
    @FakePerms("manage_guild")
    async def level_set(
        self,
        ctx: Context,
        member: discord.Member,
        lvl: int,
        kind: Optional[Literal["message", "voice"]] = "message",
    ):
        if lvl < 0:
            return await ctx.warn(await ctx.tr("config.level.negative_level"))

        voice = kind == "voice"
        cfg = await self.bot.db.fetchrow(
            "SELECT formula_multiplier, stack_roles FROM level.config WHERE guild_id=$1",
            ctx.guild.id,
        )
        multi = float(cfg["formula_multiplier"]) if cfg else 1.0
        total = required_xp(lvl, multi)

        if voice:
            await self.bot.db.execute(
                """INSERT INTO level.member (guild_id, user_id, voice_level, voice_total_xp, voice_xp)
                   VALUES ($1, $2, $3, $4, 0)
                   ON CONFLICT (guild_id, user_id) DO UPDATE
                   SET voice_level = EXCLUDED.voice_level,
                       voice_total_xp = EXCLUDED.voice_total_xp,
                       voice_xp = 0,
                       updated_at = NOW()""",
                ctx.guild.id,
                member.id,
                lvl,
                total,
            )
            stack = await self.bot.db.fetchval(
                "SELECT stack_roles FROM level.voice_config WHERE guild_id=$1", ctx.guild.id
            )
            table = "level.voice_role"
        else:
            await self.bot.db.execute(
                """INSERT INTO level.member (guild_id, user_id, level, total_xp, xp) VALUES ($1, $2, $3, $4, 0) ON CONFLICT (guild_id, user_id) DO UPDATE SET level = EXCLUDED.level, total_xp = EXCLUDED.total_xp, xp = 0, updated_at = NOW()""",
                ctx.guild.id,
                member.id,
                lvl,
                total,
            )
            stack = cfg["stack_roles"] if cfg else False
            table = "level.role"

        granted = 0
        if lvl > 0:
            before = {r.id for r in member.roles}
            try:
                await apply_reward_roles(
                    self.bot.db,
                    member,
                    lvl,
                    bool(stack) if stack is not None else True,
                    table=table,
                )
            except Exception as exc:
                log.warning("level set: reward roles failed for %s: %s", member.id, exc)
            else:
                member = ctx.guild.get_member(member.id) or member
                granted = len({r.id for r in member.roles} - before)

        message = await ctx.tr(
            "config.level.set_voice" if voice else "config.level.set",
            member=member.display_name,
            level=lvl,
        )
        if granted:
            message += " " + await ctx.tr("config.level.set_rewards", count=granted)
        return await ctx.approve(message)

    @level.command(
        name="leaderboard",
        aliases=["lb", "top"],
        description="View the level leaderboard.",
        brief="leaderboard",
    )
    @require_leveling()
    async def level_leaderboard(self, ctx: Context):
        records = await self.bot.db.fetch(
            """SELECT user_id, level, total_xp, ROW_NUMBER() OVER (ORDER BY total_xp DESC) AS ranking FROM level.member WHERE guild_id = $1 ORDER BY total_xp DESC""",
            ctx.guild.id,
        )
        if not records:
            return await ctx.warn(await ctx.tr("config.level.no_xp"))

        author_rank = await self.bot.db.fetchval(
            """SELECT ranking FROM (SELECT user_id, ROW_NUMBER() OVER (ORDER BY total_xp DESC) AS ranking FROM level.member WHERE guild_id = $1) ranks WHERE user_id = $2""",
            ctx.guild.id,
            ctx.author.id,
        )
        author_rank_text = f"#{author_rank} of {len(records)}" if author_rank else "N/A"

        url = "render://activity/leaderboard"
        per_page = 5
        total_pages = max(1, (len(records) + per_page - 1) // per_page)

        async def file_factory(page_index: int):
            start = page_index * per_page
            chunk = records[start : start + per_page]
            users = []
            for row in chunk:
                user_id = row["user_id"]
                member = ctx.guild.get_member(user_id)
                if not member:
                    try:
                        member = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
                    except Exception:
                        member = None

                username = member.display_name if member else f"User {user_id}"
                details = f"Lv. {row['level']} • @{member.name if member else 'unknown'}"
                avatar = (
                    member.display_avatar.url
                    if member
                    else "https://cdn.discordapp.com/embed/avatars/0.png"
                )
                users.append(
                    {
                        "rank": row["ranking"],
                        "username": username,
                        "details": details,
                        "avatar_url": avatar,
                        "value": f"{row['total_xp']:,}",
                        "label": "TOTAL XP",
                    }
                )

            payload = {"title": "", "subtitle": "", "footer": "", "users": users}

            async with RenderSession() as session:
                async with session.post(url, json=payload) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        return [discord.File(fp=io.BytesIO(data), filename="leaderboard.png")]
            return []

        embeds = []
        for i in range(total_pages):
            embed = discord.Embed(
                title="All Time Leaderboard",
                color=ctx.color,
            )
            embed.set_image(url="attachment://leaderboard.png")
            embed.set_footer(text=f"Your Server Rank: {author_rank_text}")
            embeds.append(embed)

        paginator = FullPaginator(
            ctx,
            entries=embeds,
            file_factory=file_factory,
        )
        await paginator.start()

    @level_voice.command(
        name="leaderboard",
        aliases=["lb", "top"],
        description="View the voice level leaderboard.",
        brief="leaderboard",
    )
    @require_leveling()
    async def level_voice_leaderboard(self, ctx: Context):
        records = await self.bot.db.fetch(
            """SELECT user_id, voice_level, voice_total_xp, ROW_NUMBER() OVER (ORDER BY voice_total_xp DESC) AS ranking FROM level.member WHERE guild_id = $1 AND voice_total_xp > 0 ORDER BY voice_total_xp DESC""",
            ctx.guild.id,
        )
        if not records:
            return await ctx.warn(await ctx.tr("config.level.no_xp"))

        author_rank = await self.bot.db.fetchval(
            """SELECT ranking FROM (SELECT user_id, ROW_NUMBER() OVER (ORDER BY voice_total_xp DESC) AS ranking FROM level.member WHERE guild_id = $1 AND voice_total_xp > 0) ranks WHERE user_id = $2""",
            ctx.guild.id,
            ctx.author.id,
        )
        author_rank_text = f"#{author_rank} of {len(records)}" if author_rank else "N/A"

        url = "render://activity/leaderboard"
        per_page = 5
        total_pages = max(1, (len(records) + per_page - 1) // per_page)

        async def file_factory(page_index: int):
            start = page_index * per_page
            chunk = records[start : start + per_page]
            users = []
            for row in chunk:
                user_id = row["user_id"]
                member = ctx.guild.get_member(user_id)
                if not member:
                    try:
                        member = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
                    except Exception:
                        member = None

                username = member.display_name if member else f"User {user_id}"
                details = f"Lv. {row['voice_level']} • @{member.name if member else 'unknown'}"
                avatar = (
                    member.display_avatar.url
                    if member
                    else "https://cdn.discordapp.com/embed/avatars/0.png"
                )
                users.append(
                    {
                        "rank": row["ranking"],
                        "username": username,
                        "details": details,
                        "avatar_url": avatar,
                        "value": f"{row['voice_total_xp']:,}",
                        "label": "VOICE XP",
                    }
                )

            payload = {"title": "", "subtitle": "", "footer": "", "users": users}

            async with RenderSession() as session:
                async with session.post(url, json=payload) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        return [discord.File(fp=io.BytesIO(data), filename="leaderboard.png")]
            return []

        embeds = []
        for i in range(total_pages):
            embed = discord.Embed(
                title="Voice Leaderboard",
                color=ctx.color,
            )
            embed.set_image(url="attachment://leaderboard.png")
            embed.set_footer(text=f"Your Server Rank: {author_rank_text}")
            embeds.append(embed)

        paginator = FullPaginator(
            ctx,
            entries=embeds,
            file_factory=file_factory,
        )
        await paginator.start()

    @level.group(
        name="toprole",
        description="Give a role to the #1 XP member.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def level_toprole(self, ctx: Context):
        return await ctx.send_help(ctx.command)

    @level_toprole.command(
        name="set", brief="@TopXP", description="Enable the top-XP role feature."
    )
    @FakePerms("manage_guild")
    async def level_toprole_set(self, ctx: Context, *, role: discord.Role):
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(await ctx.tr("config.level.role_too_high"))
        if role.managed:
            return await ctx.warn(await ctx.tr("config.level.role_managed"))
        if problem := role_grant_problem(role, ctx.author):  # given out automatically
            return await ctx.warn(await ctx.tr(problem, role=role.mention))
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )
        await self.bot.db.execute(
            """INSERT INTO level.config (guild_id, top_role_id, top_role_enabled) VALUES ($1, $2, TRUE) ON CONFLICT (guild_id) DO UPDATE SET top_role_id = EXCLUDED.top_role_id, top_role_enabled = TRUE, updated_at = NOW()""",
            ctx.guild.id,
            role.id,
        )
        return await ctx.approve(await ctx.tr("config.level.toprole_set", role=role.mention))

    @level_toprole.command(name="disable", description="Disable the top-XP role feature.")
    @FakePerms("manage_guild")
    async def level_toprole_disable(self, ctx: Context):
        await self.bot.db.execute(
            """INSERT INTO level.config (guild_id, top_role_enabled) VALUES ($1, FALSE) ON CONFLICT (guild_id) DO UPDATE SET top_role_enabled = FALSE, updated_at = NOW()""",
            ctx.guild.id,
        )
        return await ctx.approve(await ctx.tr("config.level.toprole_disabled"))
