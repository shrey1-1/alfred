# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import logging
from contextlib import suppress

from cogs.setup.modules._header import *

_clog = logging.getLogger("slug.counter.ipc")

_COUNTER_TYPES = {
    "members": "Total member count",
    "online_members": "Online members",
    "offline_members": "Offline members",
    "users": "Total humans",
    "online_humans": "Online humans",
    "offline_humans": "Offline humans",
    "bots": "Total bots",
    "online_bots": "Online bots",
    "offline_bots": "Offline bots",
    "connected": "Members in voice",
    "boosts": "Server boost count",
    "boosters": "Server booster count",
    "roles": "Role count",
    "channels": "Channel count",
    "text": "Text channel count",
    "voice": "Voice channel count",
    "forum": "Forum channel count",
    "announce": "Announcement channel count",
    "stage": "Stage channel count",
    "categories": "Category count",
    "emojis": "Emoji count",
    "stickers": "Sticker count",
}


def _format_compact(n: int) -> str:
    if n < 1000:
        return str(n)
    if n < 1_000_000:
        v = n / 1000
        return f"{v:.1f}k".replace(".0k", "k")
    v = n / 1_000_000
    return f"{v:.1f}M".replace(".0M", "M")


_NEEDS_MEMBERS = {"users", "bots"}


async def _resolve_members(guild: discord.Guild) -> list[discord.Member] | None:
    if guild.chunked:
        return list(guild.members)
    try:
        members = await guild.chunk(cache=False)
    except Exception:
        return None
    total = guild.member_count
    if total is not None and len(members) != total:
        return None
    return members


def _get_counter_value(
    guild: discord.Guild,
    counter_type: str,
    compact: bool = False,
    members: list[discord.Member] | None = None,
) -> str:
    def _f(n: int) -> str:
        return _format_compact(n) if compact else str(n)

    total = guild.member_count or len(guild.members)
    if counter_type == "members":
        return _f(total)
    elif counter_type == "online_members":
        return _f(sum(len(vc.members) for vc in guild.voice_channels))
    elif counter_type == "offline_members":
        return _f(max(0, total - sum(len(vc.members) for vc in guild.voice_channels)))
    elif counter_type == "users":
        if members:
            return _f(sum(1 for m in members if not m.bot))
        return _f(total)
    elif counter_type == "online_humans":
        return _f(sum(1 for vc in guild.voice_channels for m in vc.members if not m.bot))
    elif counter_type == "offline_humans":
        return _f(max(0, total - sum(len(vc.members) for vc in guild.voice_channels)))
    elif counter_type == "bots":
        if members:
            return _f(sum(1 for m in members if m.bot))
        return _f(sum(1 for vc in guild.voice_channels for m in vc.members if m.bot))
    elif counter_type == "online_bots":
        return _f(sum(1 for vc in guild.voice_channels for m in vc.members if m.bot))
    elif counter_type == "offline_bots":
        return _f(0)
    elif counter_type == "connected":
        return _f(sum(len(vc.members) for vc in guild.voice_channels))
    elif counter_type == "boosts":
        return _f(guild.premium_subscription_count or 0)
    elif counter_type == "boosters":
        return _f(len(guild.premium_subscribers))
    elif counter_type == "roles":
        return _f(len(guild.roles))
    elif counter_type == "channels":
        return _f(len(guild.channels))
    elif counter_type == "text":
        return _f(len(guild.text_channels))
    elif counter_type == "voice":
        return _f(len(guild.voice_channels))
    elif counter_type == "forum":
        return _f(len(getattr(guild, "forums", []) or []))
    elif counter_type == "announce":
        return _f(len([c for c in guild.text_channels if c.is_news()]))
    elif counter_type == "stage":
        return _f(len(guild.stage_channels))
    elif counter_type == "categories":
        return _f(len(guild.categories))
    elif counter_type == "emojis":
        return _f(len(guild.emojis))
    elif counter_type == "stickers":
        return _f(len(guild.stickers))
    return "0"


class CounterMixin(MixinMeta):
    def _register_counter_ipc(self) -> bool:
        # Alfred: no dashboard IPC; always start the counter update loop.
        if getattr(self.bot, "ipc", None) is not None:
            self.bot.ipc.add_handler("counter_apply", self._h_counter_apply)
        if not hasattr(self.bot, "_counter_loop_task") or self.bot._counter_loop_task.done():
            self.bot._counter_loop_task = asyncio.create_task(self._counter_update_loop())
        return True

    async def cog_load(self) -> None:
        await super().cog_load()
        self._register_counter_ipc()

    @Cog.listener("on_ready")
    async def _counter_ipc_ready(self) -> None:
        self._register_counter_ipc()

    async def _h_counter_apply(self, data: dict) -> dict:
        try:
            guild_id = int(data.get("guild_id") or 0)
            channel_id = int(data.get("channel_id") or 0)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "bad ids"}
        if not guild_id or not channel_id:
            return {"ok": False, "reason": "missing ids"}
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return {"ok": False, "reason": "guild not on cluster"}
        ch = guild.get_channel(channel_id)
        if not isinstance(ch, discord.VoiceChannel):
            return {"ok": False, "reason": "channel must be voice"}
        row = await self.bot.db.fetchrow(
            "SELECT counter_type, name_template, compact FROM public.counters WHERE guild_id = $1 AND channel_id = $2",
            guild_id,
            channel_id,
        )
        if not row:
            return {"ok": False, "reason": "counter not found"}
        members = await _resolve_members(guild) if row["counter_type"] in _NEEDS_MEMBERS else None
        value = _get_counter_value(guild, row["counter_type"], bool(row.get("compact")), members)
        new_name = (row["name_template"] or "{count}").replace("{count}", value)[:100] or value
        if ch.name == new_name:
            return {"ok": True, "renamed": False}
        try:
            await ch.edit(name=new_name, reason="Counter dashboard apply")
        except discord.HTTPException as e:
            return {"ok": False, "reason": f"rename failed: {e}"}
        return {"ok": True, "renamed": True, "new_name": new_name}

    async def _counter_update_loop(self) -> None:
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            try:
                rows = await self.bot.db.fetch(
                    "SELECT guild_id, channel_id, counter_type, name_template, compact FROM public.counters",
                )
                for r in rows:
                    guild = self.bot.get_guild(int(r["guild_id"]))
                    if not guild:
                        continue
                    ch = guild.get_channel(int(r["channel_id"]))
                    if not isinstance(ch, discord.VoiceChannel):
                        continue
                    members = (
                        await _resolve_members(guild)
                        if r["counter_type"] in _NEEDS_MEMBERS
                        else None
                    )
                    value = _get_counter_value(
                        guild, r["counter_type"], bool(r.get("compact")), members
                    )
                    new_name = (r["name_template"] or "{count}").replace("{count}", value)[
                        :100
                    ] or value
                    if ch.name == new_name:
                        continue
                    with suppress(discord.HTTPException):
                        await ch.edit(name=new_name, reason="Counter periodic update")
                    await asyncio.sleep(1)
            except Exception:
                _clog.exception("counter update loop failed")
            await asyncio.sleep(600)

    @group(
        name="counter",
        description="Create stat counter channels for your server.",
        invoke_without_command=True,
    )
    async def counter(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @counter.group(
        name="create",
        description="Create a new counter channel.",
        invoke_without_command=True,
    )
    @FakePerms("manage_channels")
    @cooldown(1, 30, BucketType.guild)
    async def counter_create(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    async def _make_counter(
        self,
        ctx: Context,
        counter_type: str,
        name_template: str,
    ) -> None:
        existing = await ctx.bot.db.fetchval(
            "SELECT COUNT(*) FROM public.counters WHERE guild_id = $1",
            ctx.guild.id,
        )
        from bot.slug.compat import enforce_limit

        err = await enforce_limit(
            self.bot,
            ctx,
            "counter",
            "SELECT COUNT(*) FROM public.counters WHERE guild_id = $1",
            ctx.guild.id,
        )
        if err:
            return await ctx.error(err)
        _ = existing
        members = await _resolve_members(ctx.guild) if counter_type in _NEEDS_MEMBERS else None
        value = _get_counter_value(ctx.guild, counter_type, members=members)
        channel_name = name_template.format(count=value)
        category = None
        channel = await ctx.guild.create_voice_channel(
            name=channel_name,
            category=category,
            reason=f"Counter created by {ctx.author}",
        )
        await ctx.bot.db.execute(
            """INSERT INTO public.counters (guild_id, channel_id, counter_type, name_template)
            VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING""",
            ctx.guild.id,
            channel.id,
            counter_type,
            name_template,
        )
        await ctx.approve(await ctx.tr("config.counter.created", channel=channel.mention))

    @counter_create.command(name="members", description="Counter for total member count.")
    @FakePerms("manage_channels")
    async def counter_create_members(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "members", "Members: {count}")

    @counter_create.command(name="users", description="Counter for human member count.")
    @FakePerms("manage_channels")
    async def counter_create_users(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "users", "Users: {count}")

    @counter_create.command(name="bots", description="Counter for bot count.")
    @FakePerms("manage_channels")
    async def counter_create_bots(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "bots", "Bots: {count}")

    @counter_create.command(name="connected", description="Counter for members in voice.")
    @FakePerms("manage_channels")
    async def counter_create_connected(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "connected", "In Voice: {count}")

    @counter_create.command(name="boosts", description="Counter for server boost count.")
    @FakePerms("manage_channels")
    async def counter_create_boosts(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "boosts", "Boosts: {count}")

    @counter_create.command(name="boosters", description="Counter for server booster count.")
    @FakePerms("manage_channels")
    async def counter_create_boosters(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "boosters", "Boosters: {count}")

    @counter_create.command(name="roles", description="Counter for role count.")
    @FakePerms("manage_channels")
    async def counter_create_roles(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "roles", "Roles: {count}")

    @counter_create.command(name="channels", description="Counter for total channel count.")
    @FakePerms("manage_channels")
    async def counter_create_channels(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "channels", "Channels: {count}")

    @counter_create.command(name="text", description="Counter for text channel count.")
    @FakePerms("manage_channels")
    async def counter_create_text(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "text", "Text: {count}")

    @counter_create.command(name="voice", description="Counter for voice channel count.")
    @FakePerms("manage_channels")
    async def counter_create_voice(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "voice", "Voice: {count}")

    @counter_create.command(name="announce", description="Counter for announcement channel count.")
    @FakePerms("manage_channels")
    async def counter_create_announce(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "announce", "News: {count}")

    @counter_create.command(name="stage", description="Counter for stage channel count.")
    @FakePerms("manage_channels")
    async def counter_create_stage(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "stage", "Stage: {count}")

    @counter_create.command(name="categories", description="Counter for category count.")
    @FakePerms("manage_channels")
    async def counter_create_categories(
        self,
        ctx: Context,
    ) -> None:
        await self._make_counter(ctx, "categories", "Categories: {count}")

    @counter.command(
        name="delete",
        description="Delete a counter channel.",
        brief="#Members:-1234",
    )
    @FakePerms("manage_channels")
    async def counter_delete(
        self,
        ctx: Context,
        channel: discord.VoiceChannel,
    ) -> None:
        result = await ctx.bot.db.execute(
            "DELETE FROM public.counters WHERE guild_id = $1 AND channel_id = $2",
            ctx.guild.id,
            channel.id,
        )
        if result == "DELETE 0":
            return await ctx.error(
                await ctx.tr("config.counter.not_a_counter", channel=channel.mention)
            )
        await channel.delete(reason=f"Counter deleted by {ctx.author}")
        await ctx.approve(await ctx.tr("config.counter.deleted"))

    @counter.command(
        name="view",
        description="View all counter channels in this server.",
    )
    async def counter_view(
        self,
        ctx: Context,
    ) -> None:
        rows = await ctx.bot.db.fetch(
            "SELECT channel_id, counter_type FROM public.counters WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.counter.list_empty"))
        entries = []
        for r in rows:
            ch = ctx.guild.get_channel(r["channel_id"])
            ch_str = ch.mention if ch else f"`{r['channel_id']}`"
            entries.append(f"{ch_str} — `{r['counter_type']}`")
        title = await ctx.tr("config.counter.list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(entries, 10):
            embed = discord.Embed(
                title=title,
                description="\n".join(chunk),
                color=ctx.color,
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()

    @counter.command(
        name="reset",
        description="Delete all counter channels in this server.",
    )
    @FakePerms("manage_channels")
    async def counter_reset(
        self,
        ctx: Context,
    ) -> None:
        rows = await ctx.bot.db.fetch(
            "SELECT channel_id FROM public.counters WHERE guild_id = $1",
            ctx.guild.id,
        )
        for r in rows:
            ch = ctx.guild.get_channel(r["channel_id"])
            if ch:
                try:
                    await ch.delete(reason=f"Counter reset by {ctx.author}")
                except Exception:
                    pass
        await ctx.bot.db.execute(
            "DELETE FROM public.counters WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.counter.reset"))
