# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
"""Leveling events: XP for messages and voice, level-up messages, reward roles.

slug kept these in its general event cogs (extensions/events/message/message.py,
voice/voice.py, member/member.py) next to unrelated features; only the leveling
methods are copied here. Changes: reward and top-XP roles go through
cogs/setup/leveling/rewards.py, which refuses roles with any moderator or admin
power, and slug's paid-tier XP bonus is gone (Alfred has no tiers).
"""

from __future__ import annotations

import asyncio
import random
import time
from contextlib import suppress
from contextlib import suppress as _suppress
from typing import Optional

import discord
from discord import HTTPException, Member, VoiceState
from discord.ext import commands, tasks
from discord.ext.commands import Cog

from bot.slug.compat import COLORS, EMOJIS, MixinMeta, log, resolve_locale, tr
from bot.slug.parser.embeds import resolve_embed_references
from bot.slug.parser.parser import EmbedParser
from bot.slug.parser.TagScript.executor import ActionExecutor
from bot.slug.parser.TagScript.script import Script
from cogs.setup.leveling import LevelData, required_xp
from cogs.setup.leveling.rewards import apply_reward_roles, update_top_role
from cogs.setup.leveling.voice import (
    fetch_voice_level_config,
    remove_voice_active,
    tick_voice_xp,
    upsert_voice_active,
)

_BATCH_WINDOW = 3.0
_ROLE_QUEUE_CONCURRENCY = 1


class LevelingListenerMixin(MixinMeta):
    """Needs, on the cog: _cooldowns, _levelup_queues, _levelup_tasks, _role_semaphores
    (set in Setup.__init__) and _voice_level_tick started in cog_load."""

    # from slug message.py
    def _role_sem(self, guild_id: int) -> asyncio.Semaphore:
        if guild_id not in self._role_semaphores:
            self._role_semaphores[guild_id] = asyncio.Semaphore(_ROLE_QUEUE_CONCURRENCY)
        return self._role_semaphores[guild_id]

    # from slug message.py
    async def _get_rank(self, guild_id: int, user_id: int) -> int:
        val = await self.bot.db.fetchval(
            """SELECT COUNT(*) + 1 FROM level.member
            WHERE guild_id = $1 AND total_xp > (
                SELECT COALESCE(total_xp, 0) FROM level.member
                WHERE guild_id = $1 AND user_id = $2
            )""",
            guild_id,
            user_id,
        )
        return val or 1

    # from slug message.py
    @Cog.listener("on_message")
    async def level_listener(self, message: discord.Message) -> None:
        if not message.guild:
            return
        if message.author.bot:
            return
        if not isinstance(message.author, discord.Member):
            return

        guild_id = message.guild.id
        member = message.author

        config = await self.bot.db.fetchrow(
            "SELECT * FROM level.config WHERE guild_id=$1 AND status=TRUE",
            guild_id,
        )
        if not config:
            return

        ignored_ids = await self.bot.db.fetch(
            "SELECT target_id FROM level.ignore WHERE guild_id=$1",
            guild_id,
        )
        ignored_set = {row["target_id"] for row in ignored_ids}

        channel_ids = {message.channel.id}
        parent_id = getattr(message.channel, "parent_id", None)
        if parent_id:
            channel_ids.add(parent_id)
        category_id = getattr(message.channel, "category_id", None)
        if category_id:
            channel_ids.add(category_id)

        if channel_ids & ignored_set:
            return
        if member.id in ignored_set:
            return
        if any(r.id in ignored_set for r in member.roles):
            return

        if config["ignore_commands"] and message.content.startswith(
            tuple(await self.bot.command_prefix(self.bot, message))
        ):
            return

        now = time.monotonic()
        cooldown = config["cooldown"]
        guild_cd = self._cooldowns.setdefault(guild_id, {})
        last_awarded = guild_cd.get(member.id, 0.0)

        if now - last_awarded < cooldown:
            return
        guild_cd[member.id] = now

        xp_min = int(config["xp_min"] or 0)
        xp_max = int(config["xp_max"] or 0)
        if xp_min > xp_max:
            xp_min, xp_max = xp_max, xp_min

        base_xp = random.randint(xp_min, xp_max)
        multiplier = float(config["xp_multiplier"])

        if member.premium_since:
            multiplier *= float(config["booster_multiplier"])

        role_multis = await self.bot.db.fetch(
            "SELECT role_id, multiplier FROM level.role_multiplier WHERE guild_id=$1",
            guild_id,
        )
        member_role_ids = {r.id for r in member.roles}
        for rm in role_multis:
            if rm["role_id"] in member_role_ids:
                multiplier = max(multiplier, float(rm["multiplier"]))

        xp_earned = int(base_xp * multiplier)
        if len(message.content) > 100:
            xp_earned += random.randint(1, 5)
        if message.attachments:
            xp_earned += random.randint(1, 3)

        formula_multi = float(config["formula_multiplier"])
        data = await LevelData.fetch(self.bot, guild_id, member.id)
        old_level = data.level
        new_xp = data.xp + xp_earned
        new_total_xp = data.total_xp + xp_earned
        new_level = old_level

        while new_xp >= required_xp(new_level + 1, formula_multi):
            new_xp -= required_xp(new_level + 1, formula_multi)
            new_level += 1

        await self.bot.db.execute(
            """UPDATE level.member
            SET xp = $3, level = $4, total_xp = $5, updated_at = NOW()
            WHERE guild_id = $1 AND user_id = $2""",
            guild_id,
            member.id,
            new_xp,
            new_level,
            new_total_xp,
        )

        if new_level <= old_level:
            return

        data.xp = new_xp
        data.level = new_level
        data.total_xp = new_total_xp

        if config["top_role_id"] and config["top_role_enabled"]:
            asyncio.create_task(self._safe_update_top_role(message.guild, config["top_role_id"]))

        asyncio.create_task(self._safe_apply_reward_roles(member, new_level, config["stack_roles"]))
        self._queue_levelup(message, member, data, config)

    # from slug message.py
    def _queue_levelup(
        self,
        message: discord.Message,
        member: discord.Member,
        data: LevelData,
        config,
    ) -> None:
        ch_id = message.channel.id
        self._levelup_queues[ch_id].append((message, member, data, config))

        task = self._levelup_tasks.get(ch_id)
        if task is None or task.done():
            self._levelup_tasks[ch_id] = asyncio.create_task(self._flush_levelup_queue(ch_id))

    # from slug message.py
    async def _flush_levelup_queue(self, ch_id: int) -> None:
        await asyncio.sleep(_BATCH_WINDOW)

        events = self._levelup_queues.pop(ch_id, [])
        if not events:
            return

        if len(events) == 1:
            message, member, data, config = events[0]
            await self._send_levelup(message, member, data, config)
            return

        uses_custom = any(e[3].get("embed_code") for e in events)
        if uses_custom:
            for i, (message, member, data, config) in enumerate(events):
                if i > 0:
                    await asyncio.sleep(1.5)
                await self._send_levelup(message, member, data, config)
        else:
            channel = events[0][0].channel
            guild = events[0][0].guild
            locale = await resolve_locale(self.bot, guild_id=guild.id)

            embed = discord.Embed(
                color=COLORS.NEUTRAL,
                timestamp=discord.utils.utcnow(),
            )
            embed.set_author(
                name=guild.name,
                icon_url=guild.icon.url if guild.icon else None,
            )
            embed.set_footer(text="UTC")

            lines = []
            for message, member, data, config in events:
                rank = await self._get_rank(member.guild.id, member.id)
                lines.append(
                    await tr(
                        "cogs.events.levelup_bulk",
                        locale=locale,
                        member_mention=member.mention,
                        level=data.level,
                        rank=rank,
                    )
                )

            embed.description = "\n".join(lines)

            with suppress(discord.HTTPException):
                await channel.send(embed=embed)

    # from slug message.py
    async def _send_levelup(
        self,
        message: discord.Message,
        member: discord.Member,
        data: LevelData,
        config,
    ) -> None:
        ch_id: Optional[int] = config["notification_channel_id"]
        channel: discord.abc.Messageable = (
            (message.guild.get_channel(ch_id) or message.channel) if ch_id else message.channel
        )

        rank = await self._get_rank(member.guild.id, member.id)
        formula_multi = float(config["formula_multiplier"])
        needed_xp = required_xp(data.next_level, formula_multi)

        try:
            embed_code = config["embed_code"]
        except (KeyError, Exception):
            embed_code = None

        if embed_code:
            embed_code = await resolve_embed_references(self.bot, member.guild.id, embed_code)
            extras = {
                "level.new_rank": str(data.level),
                "level.user_xp": str(data.xp),
                "level.total_xp": str(data.total_xp),
                "level.rank": str(rank),
                "level.required_xp": str(needed_xp),
                "level.next_rank": str(data.next_level),
                "level": str(data.level),
                "rank": str(rank),
                "xp": str(data.xp),
                "required.xp": str(needed_xp),
                "next.level": str(data.next_level),
                "total_xp": str(data.total_xp),
            }
            script = Script(
                embed_code,
                [(member, "target"), (member, "user")],
                extras=extras,
            )
            with suppress(discord.HTTPException):
                try:
                    await script.send(channel, ctx=message)
                except Exception as e:
                    log.error(e)
        else:
            locale = await resolve_locale(self.bot, guild_id=member.guild.id)
            with suppress(discord.HTTPException):
                await channel.send(
                    await tr(
                        "cogs.events.levelup_congrats",
                        locale=locale,
                        member_mention=member.mention,
                        level=data.level,
                    )
                    + await tr(
                        "cogs.events.levelup_rank_update",
                        locale=locale,
                        rank=rank,
                    )
                )

    # from slug message.py
    async def _safe_apply_reward_roles(
        self,
        member: discord.Member,
        new_level: int,
        stack: bool,
    ) -> None:
        async with self._role_sem(member.guild.id):
            await apply_reward_roles(self.bot.db, member, new_level, stack)

    # from slug message.py
    async def _safe_update_top_role(
        self,
        guild: discord.Guild,
        top_role_id: int,
    ) -> None:
        async with self._role_sem(guild.id):
            await update_top_role(self.bot.db, guild, top_role_id)

    # from slug voice.py
    @tasks.loop(seconds=30)
    async def _voice_level_tick(
        self,
    ) -> None:

        for guild in list(self.bot.guilds):
            try:
                config = await fetch_voice_level_config(
                    self.bot.db,
                    guild.id,
                )
                if not config or not config.enabled:
                    continue

                level_config = await self.bot.db.fetchrow(
                    "SELECT status, formula_multiplier, stack_roles, top_role_enabled, top_role_id, notification_channel_id, embed_code FROM level.config WHERE guild_id = $1",
                    guild.id,
                )
                formula_multiplier = (
                    float(level_config["formula_multiplier"])
                    if level_config and level_config["formula_multiplier"] is not None
                    else 1.0
                )

                afk = getattr(guild, "afk_channel", None)

                ignored_rows = await self.bot.db.fetch(
                    "SELECT target_id FROM level.ignore WHERE guild_id = $1",
                    guild.id,
                )
                ignored: set = {row["target_id"] for row in ignored_rows}

                for member in list(guild.members):
                    if member.bot:
                        continue

                    voice_state = getattr(member, "voice", None)
                    if not voice_state or not voice_state.channel:
                        continue

                    channel = voice_state.channel

                    if ignored:
                        if channel.id in ignored:
                            continue
                        if getattr(channel, "category_id", None) in ignored:
                            continue
                        if member.id in ignored:
                            continue
                        if any(r.id in ignored for r in member.roles):
                            continue

                    if config.require_min_members > 1:
                        try:
                            if len(getattr(channel, "members", [])) < config.require_min_members:
                                continue
                        except Exception:
                            continue
                    if config.ignore_afk_channel and afk and channel.id == afk.id:
                        continue
                    if config.ignore_muted and voice_state.self_mute:
                        continue
                    if config.ignore_deafened and voice_state.self_deaf:
                        continue
                    if config.ignore_streaming and getattr(voice_state, "self_stream", False):
                        continue

                    await upsert_voice_active(
                        self.bot.db,
                        guild_id=guild.id,
                        user_id=member.id,
                        channel_id=channel.id,
                    )

                    ready = await self.bot.db.fetchval(
                        """SELECT (NOW() - a.last_tick_at)
                                  >= (c.interval_seconds || ' seconds')::interval
                           FROM level.voice_active a
                           JOIN level.voice_config c
                             ON c.guild_id = a.guild_id
                          WHERE a.guild_id = $1
                            AND a.user_id = $2""",
                        guild.id,
                        member.id,
                    )
                    if not ready:
                        continue

                    result = await tick_voice_xp(
                        self.bot.db,
                        guild_id=guild.id,
                        user_id=member.id,
                        xp=config.xp_per_interval,
                        formula_multiplier=formula_multiplier,
                        merge_xp=config.merge_xp,
                    )

                    if result:
                        old_level, new_level, data = result
                        if new_level > old_level:
                            asyncio.create_task(
                                apply_reward_roles(
                                    self.bot.db,
                                    member,
                                    new_level,
                                    config.stack_roles,
                                    table="level.voice_role",
                                )
                            )
                            if (
                                level_config
                                and level_config["top_role_enabled"]
                                and level_config["top_role_id"]
                            ):
                                asyncio.create_task(
                                    update_top_role(self.bot.db, guild, level_config["top_role_id"])
                                )

                            notif_ch_id = config.notification_channel_id or (
                                level_config["notification_channel_id"] if level_config else None
                            )
                            if notif_ch_id:
                                notif_ch = guild.get_channel(notif_ch_id)
                                if notif_ch:
                                    locale = await resolve_locale(self.bot, guild_id=guild.id)

                                    if config.merge_xp:
                                        rank_val = await self.bot.db.fetchval(
                                            """SELECT COUNT(*) + 1 FROM level.member
                                            WHERE guild_id = $1 AND total_xp > (
                                                SELECT COALESCE(total_xp, 0) FROM level.member
                                                WHERE guild_id = $1 AND user_id = $2
                                            )""",
                                            guild.id,
                                            member.id,
                                        )
                                    else:
                                        rank_val = await self.bot.db.fetchval(
                                            """SELECT COUNT(*) + 1 FROM level.member
                                            WHERE guild_id = $1 AND voice_total_xp > (
                                                SELECT COALESCE(voice_total_xp, 0) FROM level.member
                                                WHERE guild_id = $1 AND user_id = $2
                                            )""",
                                            guild.id,
                                            member.id,
                                        )
                                    embed_code = config.embed_code or (
                                        level_config["embed_code"] if level_config else None
                                    )
                                    if embed_code:
                                        with suppress(Exception):
                                            await self._send_voice_levelup_embed(
                                                notif_ch,
                                                member,
                                                embed_code,
                                                new_level,
                                                rank_val or 1,
                                                data,
                                            )
                                    else:
                                        with suppress(Exception):
                                            await notif_ch.send(
                                                await tr(
                                                    "cogs.events.levelup_congrats",
                                                    locale=locale,
                                                    member_mention=member.mention,
                                                    level=new_level,
                                                )
                                                + await tr(
                                                    "cogs.events.levelup_rank_update",
                                                    locale=locale,
                                                    rank=rank_val or 1,
                                                )
                                            )
            except Exception as e:
                import traceback

                with open("voice_error.txt", "a") as f:
                    traceback.print_exc(file=f)
                continue

    # from slug voice.py
    async def _send_voice_levelup_embed(
        self,
        channel,
        member,
        code: str,
        new_level: int,
        rank_val: int,
        data,
    ) -> None:
        class _Ctx:
            def __init__(s, m, ch):
                s.author = m
                s.guild = m.guild
                s.channel = ch
                s.bot = m.guild.me._state._get_client()

        extras = {
            "level.new_rank": str(new_level),
            "level.rank": str(rank_val),
            "level.user_xp": str(data.voice_xp),
            "level.total_xp": str(data.voice_total_xp),
            "level": str(new_level),
            "rank": str(rank_val),
            "xp": str(data.voice_xp),
            "total_xp": str(data.voice_total_xp),
        }
        code = await resolve_embed_references(self.bot, member.guild.id, code)
        script = ActionExecutor._replace_placeholders(code, _Ctx(member, channel), extras=extras)
        response = EmbedParser().parse(script)
        view = response.layout_view or response.view
        content = None if (response.layout_view and not response.embeds) else response.content
        if response.embeds:
            await channel.send(content=content, embeds=response.embeds, view=view)
        elif content or view:
            await channel.send(content, view=view)

    # from slug voice.py
    @_voice_level_tick.before_loop
    async def _before_voice_level_tick(
        self,
    ) -> None:
        await self.bot.wait_until_ready()

    # from slug voice.py
    @Cog.listener("on_voice_state_update")
    async def voice_level_listener(
        self,
        member: discord.Member,
        before: VoiceState,
        after: VoiceState,
    ) -> None:
        if member.bot:
            return

        guild = getattr(member, "guild", None)
        if not guild:
            return

        if after is None or after.channel is None:
            await remove_voice_active(
                self.bot.db,
                guild_id=guild.id,
                user_id=member.id,
            )
            return

        await upsert_voice_active(
            self.bot.db,
            guild_id=guild.id,
            user_id=member.id,
            channel_id=after.channel.id,
        )

    # from slug member.py
    @commands.Cog.listener("on_member_join")
    async def restore_level_rewards(
        self,
        member: Member,
    ) -> None:
        """Level progress survives a leave, so the reward roles should too."""
        if member.bot:
            return

        progress = await self.bot.db.fetchrow(
            "SELECT level, voice_level FROM level.member WHERE guild_id = $1 AND user_id = $2",
            member.guild.id,
            member.id,
        )
        if not progress:
            return

        from extensions.features.leveling.rewards import apply_reward_roles

        if progress["level"] > 0:
            config = await self.bot.db.fetchrow(
                "SELECT status, stack_roles FROM level.config WHERE guild_id = $1",
                member.guild.id,
            )
            if config and config["status"]:
                with suppress(HTTPException):
                    await apply_reward_roles(
                        self.bot.db,
                        member,
                        progress["level"],
                        bool(config["stack_roles"]),
                    )

        if progress["voice_level"] > 0:
            voice_config = await self.bot.db.fetchrow(
                "SELECT enabled, stack_roles FROM level.voice_config WHERE guild_id = $1",
                member.guild.id,
            )
            if voice_config and voice_config["enabled"]:
                with suppress(HTTPException):
                    await apply_reward_roles(
                        self.bot.db,
                        member,
                        progress["voice_level"],
                        bool(voice_config["stack_roles"]),
                        table="level.voice_role",
                    )
