# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Optional

import discord

from cogs.setup.modules._header import *


def _star_emoji(count: int) -> str:
    if count >= 25:
        return "✨"
    if count >= 10:
        return "💫"
    if count >= 5:
        return "🌟"
    return "⭐"


class StarboardMixin(MixinMeta):
    async def cog_load(self) -> None:
        await super().cog_load()
        self._star_queue: dict[tuple[int, str], list[tuple[int, int]]] = defaultdict(list)
        self._star_task: Optional[asyncio.Task] = asyncio.create_task(self._process_star_queue())

    def cog_unload_starboard(self) -> None:
        task = getattr(self, "_star_task", None)
        if task and not task.done():
            task.cancel()

    async def _process_star_queue(self) -> None:
        await self.bot.wait_until_ready()
        while True:
            await asyncio.sleep(5)
            for (guild_id, emoji), items in list(self._star_queue.items()):
                self._star_queue.pop((guild_id, emoji), None)
                for message_id, channel_id in items:
                    try:
                        await self._update_star_entry(guild_id, emoji, message_id, channel_id)
                    except Exception:
                        pass
                    await asyncio.sleep(0.3)

    async def _board_passes_exceptions(
        self,
        board_id: int,
        channel_mode: str,
        role_mode: str,
        user_mode: str,
        message: discord.Message,
    ) -> bool:
        excs = await self.bot.db.fetch(
            "SELECT kind, target_id FROM public.starboard_exceptions WHERE board_id = $1",
            board_id,
        )
        by_kind: dict[str, set[int]] = {"channel": set(), "role": set(), "user": set()}
        for e in excs:
            by_kind[e["kind"]].add(int(e["target_id"]))

        ch_ids = {message.channel.id}
        if message.channel.category_id:
            ch_ids.add(message.channel.category_id)
        ch_match = bool(ch_ids & by_kind["channel"])
        if channel_mode == "allow" and not ch_match:
            return False
        if channel_mode == "block" and ch_match:
            return False

        author = message.author
        member = message.guild.get_member(author.id) if message.guild else None
        role_ids = {r.id for r in (member.roles if member else [])}
        role_match = bool(role_ids & by_kind["role"])
        if role_mode == "allow" and not role_match:
            return False
        if role_mode == "block" and role_match:
            return False

        user_match = author.id in by_kind["user"]
        if user_mode == "allow" and not user_match:
            return False
        if user_mode == "block" and user_match:
            return False

        return True

    async def _update_star_entry(
        self,
        guild_id: int,
        emoji: str,
        message_id: int,
        channel_id: int,
    ) -> None:
        boards = await self.bot.db.fetch(
            "SELECT * FROM public.starboards WHERE guild_id = $1 AND $2 = ANY(emojis) AND enabled = TRUE",
            guild_id,
            emoji,
        )
        if not boards:
            return

        guild = self.bot.get_guild(guild_id)
        if not guild:
            return

        src_channel = guild.get_channel(channel_id)
        if not isinstance(src_channel, discord.TextChannel):
            return

        try:
            message = await src_channel.fetch_message(message_id)
        except discord.HTTPException:
            return

        reaction = None
        for r in message.reactions:
            if str(r.emoji) == emoji:
                reaction = r
                break
        star_count = reaction.count if reaction else 0

        for board in boards:
            board_id = int(board["id"])
            board_channel = guild.get_channel(int(board["channel_id"]))
            if not isinstance(board_channel, discord.TextChannel) or board_channel.id == channel_id:
                continue

            self_star = bool(board.get("self_star"))
            effective_star_count = star_count
            if not self_star and reaction:
                try:
                    async for user in reaction.users():
                        if user.id == message.author.id:
                            effective_star_count = max(0, effective_star_count - 1)
                            break
                except discord.HTTPException:
                    pass

            passes = await self._board_passes_exceptions(
                board_id,
                board.get("channel_mode") or "block",
                board.get("role_mode") or "block",
                board.get("user_mode") or "block",
                message,
            )

            entry_row = await self.bot.db.fetchrow(
                "SELECT board_message_id, star_id FROM public.starboard_entries WHERE guild_id = $1 AND message_id = $2 AND emoji = $3 AND board_id = $4",
                guild_id,
                message_id,
                emoji,
                board_id,
            )

            threshold = int(board["threshold"])
            color = board.get("color") or 0xFFD700

            if effective_star_count < threshold or not passes:
                if entry_row and entry_row["board_message_id"]:
                    try:
                        bm = await board_channel.fetch_message(entry_row["board_message_id"])
                        await bm.delete()
                    except discord.HTTPException:
                        pass
                await self.bot.db.execute(
                    "DELETE FROM public.starboard_entries WHERE guild_id = $1 AND message_id = $2 AND emoji = $3 AND board_id = $4",
                    guild_id,
                    message_id,
                    emoji,
                    board_id,
                )
                continue

            display_emoji = _star_emoji(effective_star_count) if emoji == "⭐" else emoji
            embed = self._build_star_embed(message, color)

            if entry_row and entry_row["board_message_id"]:
                star_id = entry_row["star_id"]
                content = f"{display_emoji} **#{star_id}**"
                try:
                    bm = await board_channel.fetch_message(entry_row["board_message_id"])
                    await bm.edit(content=content, embed=embed)
                    await self.bot.db.execute(
                        "UPDATE public.starboard_entries SET star_count = $1 WHERE guild_id = $2 AND message_id = $3 AND emoji = $4 AND board_id = $5",
                        effective_star_count,
                        guild_id,
                        message_id,
                        emoji,
                        board_id,
                    )
                except discord.HTTPException:
                    pass
            else:
                star_id = await self.bot.db.fetchval(
                    "SELECT COALESCE(MAX(star_id), 0) + 1 FROM public.starboard_entries WHERE guild_id = $1",
                    guild_id,
                )
                content = f"{display_emoji} **#{star_id}**"
                try:
                    bm = await board_channel.send(content=content, embed=embed)
                    await self.bot.db.execute(
                        """
                        INSERT INTO public.starboard_entries (guild_id, message_id, emoji, star_id, star_count, board_message_id, board_id)
                        VALUES ($1, $2, $3, $4, $5, $6, $7)
                        ON CONFLICT (guild_id, message_id, emoji)
                        DO UPDATE SET star_id = $4, star_count = $5, board_message_id = $6, board_id = $7
                        """,
                        guild_id,
                        message_id,
                        emoji,
                        star_id,
                        effective_star_count,
                        bm.id,
                        board_id,
                    )
                except discord.HTTPException:
                    pass

    def _build_star_embed(
        self,
        message: discord.Message,
        color: int,
    ) -> discord.Embed:
        embed = discord.Embed(
            description=message.content or "",
            color=color,
            timestamp=message.created_at,
        )
        embed.set_author(
            name=message.author.display_name,
            icon_url=message.author.display_avatar.url,
        )
        embed.add_field(
            name="",
            value=f"{message.channel.mention}\n[Jump to message]({message.jump_url})",
            inline=False,
        )
        if message.attachments:
            img = discord.utils.find(
                lambda a: a.content_type and a.content_type.startswith("image/"),
                message.attachments,
            )
            if img:
                embed.set_image(url=img.url)
        return embed

    @group(
        name="starboard",
        description="Manage starboard channels.",
        invoke_without_command=True,
    )
    async def starboard(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @starboard.command(
        name="create",
        aliases=["add"],
        brief="board1 #starboard ⭐ 5",
        description="Create a new starboard.",
    )
    @FakePerms("manage_guild")
    async def starboard_create(
        self,
        ctx: Context,
        name: str,
        channel: discord.TextChannel,
        emoji: str,
        threshold: int = 3,
    ) -> None:
        if threshold < 1:
            return await ctx.warn("Threshold must be at least 1.")
        from bot.slug.compat import enforce_limit

        err = await enforce_limit(
            self.bot,
            ctx,
            "starboard",
            "SELECT COUNT(*) FROM public.starboards WHERE guild_id = $1",
            ctx.guild.id,
        )
        if err:
            return await ctx.error(err)
        row = await self.bot.db.fetchrow(
            """INSERT INTO public.starboards (guild_id, name, channel_id, emojis, threshold)
               VALUES ($1, $2, $3, $4, $5) RETURNING id""",
            ctx.guild.id,
            name,
            channel.id,
            [emoji],
            threshold,
        )
        await ctx.approve(
            f"Created starboard **{name}** in {channel.mention} for {emoji} (threshold **{threshold}**). ID `{row['id']}`"
        )

    @starboard.command(
        name="delete",
        aliases=["remove"],
        brief="board1",
        description="Delete a starboard by name.",
    )
    @FakePerms("manage_guild")
    async def starboard_delete(
        self,
        ctx: Context,
        *,
        name: str,
    ) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.starboards WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if result == "DELETE 0":
            return await ctx.warn(f"No starboard named **{name}**.")
        await ctx.approve(f"Deleted starboard **{name}**.")

    @starboard.command(
        name="emoji",
        brief="add board1 🌟",
        description="Add or remove a trigger emoji on a board.",
    )
    @FakePerms("manage_guild")
    async def starboard_emoji(
        self,
        ctx: Context,
        action: str,
        name: str,
        emoji: str,
    ) -> None:
        action = action.lower()
        if action not in ("add", "remove"):
            return await ctx.warn("Action must be `add` or `remove`.")
        row = await self.bot.db.fetchrow(
            "SELECT id, emojis FROM public.starboards WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if not row:
            return await ctx.warn(f"No starboard named **{name}**.")
        emojis = list(row["emojis"] or [])
        if action == "add":
            if emoji in emojis:
                return await ctx.warn(f"{emoji} already on **{name}**.")
            emojis.append(emoji)
        else:
            if emoji not in emojis:
                return await ctx.warn(f"{emoji} not on **{name}**.")
            emojis.remove(emoji)
        await self.bot.db.execute(
            "UPDATE public.starboards SET emojis = $1, updated_at = NOW() WHERE id = $2",
            emojis,
            int(row["id"]),
        )
        await ctx.approve(
            f"{'Added' if action == 'add' else 'Removed'} {emoji} {'to' if action == 'add' else 'from'} **{name}**."
        )

    @starboard.command(
        name="list",
        description="List all starboards.",
    )
    @FakePerms("manage_guild")
    async def starboard_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT id, name, channel_id, emojis, threshold, enabled FROM public.starboards WHERE guild_id = $1 ORDER BY created_at",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral("No starboards configured.")
        lines = []
        for r in rows:
            emojis_str = " ".join(r["emojis"] or [])
            state = EMOJIS.CONTEXT.APPROVE if r["enabled"] else EMOJIS.CONTEXT.DENY
            lines.append(
                f"{state} **{r['name']}** — <#{r['channel_id']}> {emojis_str} (≥{r['threshold']})"
            )
        embed = discord.Embed(
            title="Starboards",
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)

    @starboard.group(
        name="exception",
        description="Manage exceptions for a starboard.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def starboard_exception(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @starboard_exception.command(
        name="add",
        brief="board1 @user / #channel / @role",
        description="Add an exception to a starboard.",
    )
    @FakePerms("manage_guild")
    async def starboard_exception_add(
        self,
        ctx: Context,
        name: str,
        target: Union[discord.Member, discord.Role, discord.TextChannel],
    ) -> None:
        board_id = await self.bot.db.fetchval(
            "SELECT id FROM public.starboards WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if not board_id:
            return await ctx.warn(f"No starboard named **{name}**.")
        kind = (
            "user"
            if isinstance(target, discord.Member)
            else "role"
            if isinstance(target, discord.Role)
            else "channel"
        )
        await self.bot.db.execute(
            "INSERT INTO public.starboard_exceptions (board_id, kind, target_id) VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
            int(board_id),
            kind,
            target.id,
        )
        await ctx.approve(f"Added {kind} exception {target.mention} to **{name}**.")

    @starboard_exception.command(
        name="remove",
        brief="board1 @user / #channel / @role",
        description="Remove an exception from a starboard.",
    )
    @FakePerms("manage_guild")
    async def starboard_exception_remove(
        self,
        ctx: Context,
        name: str,
        target: Union[discord.Member, discord.Role, discord.TextChannel],
    ) -> None:
        board_id = await self.bot.db.fetchval(
            "SELECT id FROM public.starboards WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if not board_id:
            return await ctx.warn(f"No starboard named **{name}**.")
        kind = (
            "user"
            if isinstance(target, discord.Member)
            else "role"
            if isinstance(target, discord.Role)
            else "channel"
        )
        res = await self.bot.db.execute(
            "DELETE FROM public.starboard_exceptions WHERE board_id = $1 AND kind = $2 AND target_id = $3",
            int(board_id),
            kind,
            target.id,
        )
        if res == "DELETE 0":
            return await ctx.warn(f"No matching exception on **{name}**.")
        await ctx.approve(f"Removed {kind} exception {target.mention} from **{name}**.")
