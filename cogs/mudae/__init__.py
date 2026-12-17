"""remind mudae: read Mudae's $tu reply, then ping the member in that channel when each
timer (claim, rolls, daily, kakera react, $dk, vote) comes back."""

from __future__ import annotations

import logging
import re
import time
from contextlib import suppress
from datetime import timedelta

import discord
from discord.ext import commands, tasks
from discord.utils import utcnow

from bot.context import Context

log = logging.getLogger("alfred")
MUDAE_ID = 432610292342587392
_TU_CMD = re.compile(r"^\S?(tu|timersup)\b", re.I)  # any one-character Mudae prefix
_TU_WINDOW = 30.0  # seconds between someone's $tu and Mudae's reply
_NAME = re.compile(r"^\*\*(.+?)\*\*,")
_DURATION = re.compile(r"\*\*(?:(\d+)h)?\s*(\d+)?\*\*\s*min")
# First keyword found in a $tu line names its timer; order matters ("rolls reset in stock").
_KINDS = [
    ("claim", "claim"),
    ("rolls reset in", "rolls"),
    ("$daily", "daily"),
    ("react to kakera", "kakera react"),
    ("$dk", "$dk"),
    ("vote", "vote"),
]


def parse_tu(text: str) -> tuple[str | None, dict[str, int]]:
    """Mudae's $tu reply -> (name it addresses, {timer: minutes until it's back})."""
    name = m.group(1) if (m := _NAME.match(text.strip())) else None
    timers: dict[str, int] = {}
    for line in text.splitlines():
        low = line.lower()
        kind = next((k for key, k in _KINDS if key in low), None)
        dur = _DURATION.search(line)
        if kind and dur and (dur.group(1) or dur.group(2)):
            timers[kind] = int(dur.group(1) or 0) * 60 + int(dur.group(2) or 0)
    return name, timers


class Mudae(commands.Cog):
    """Mudae timer reminders."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._last_tu: dict[int, tuple[int, float]] = {}  # channel -> (author, when)
        self._ping_loop.start()

    async def cog_unload(self) -> None:
        self._ping_loop.cancel()

    @commands.command(
        brief="mudae",
        description="Ping you here when your Mudae timers are back. Type $tu after this to sync; "
        "every $tu resyncs. `remind mudae off` stops it.",
    )
    @commands.guild_only()
    async def remind(self, ctx: Context, target: str, toggle: str = "on"):
        if target.lower() != "mudae" and target.strip("<@!>") != str(MUDAE_ID):
            return await ctx.warn("Only `remind mudae` exists for now.")
        if toggle.lower() == "off":
            await self.bot.db.execute(
                "DELETE FROM public.mudae_subs WHERE guild_id = $1 AND user_id = $2",
                ctx.guild.id,
                ctx.author.id,
            )
            return await ctx.approve("Mudae reminders off.")
        await self.bot.db.execute(
            "INSERT INTO public.mudae_subs (guild_id, user_id, channel_id) VALUES ($1, $2, $3)"
            " ON CONFLICT (guild_id, user_id) DO UPDATE SET channel_id = $3",
            ctx.guild.id,
            ctx.author.id,
            ctx.channel.id,
        )
        return await ctx.approve("Now type `$tu` here and I'll sync your Mudae timers.")

    @commands.Cog.listener("on_message")
    async def _sync_from_tu(self, message: discord.Message) -> None:
        if not message.guild:
            return
        if message.author.id != MUDAE_ID:
            if not message.author.bot and _TU_CMD.match(message.content):
                self._last_tu[message.channel.id] = (message.author.id, time.monotonic())
            return
        name, timers = parse_tu(message.content)
        if not name or not timers:
            return
        # Only the person who just typed $tu here can be synced, and Mudae must be addressing
        # them: stops anyone with a copied nickname from rewriting someone else's timers.
        author_id, at = self._last_tu.pop(message.channel.id, (0, 0.0))
        member = message.guild.get_member(author_id)
        if member is None or time.monotonic() - at > _TU_WINDOW:
            return
        names = {n.lower() for n in (member.display_name, member.name, member.global_name) if n}
        if name.lower() not in names:
            return
        user_id = member.id
        if not await self.bot.db.fetchval(
            "SELECT 1 FROM public.mudae_subs WHERE guild_id = $1 AND user_id = $2",
            message.guild.id,
            user_id,
        ):
            return
        now = utcnow()
        async with self.bot.db.acquire() as conn, conn.transaction():
            await conn.execute(
                "UPDATE public.mudae_subs SET channel_id = $3 WHERE guild_id = $1 AND user_id = $2",
                message.guild.id,
                user_id,
                message.channel.id,
            )
            await conn.execute(
                "DELETE FROM public.mudae_timers WHERE guild_id = $1 AND user_id = $2",
                message.guild.id,
                user_id,
            )
            await conn.executemany(
                "INSERT INTO public.mudae_timers (guild_id, user_id, kind, due_at)"
                " VALUES ($1, $2, $3, $4)",
                [
                    (message.guild.id, user_id, kind, now + timedelta(minutes=mins))
                    for kind, mins in timers.items()
                ],
            )
        with suppress(discord.HTTPException):
            await message.add_reaction("⏰")

    @tasks.loop(seconds=30)
    async def _ping_loop(self) -> None:
        try:
            await self._send_due()
        except Exception:
            log.exception("mudae ping loop")

    async def _send_due(self) -> None:
        rows = await self.bot.db.fetch(
            "DELETE FROM public.mudae_timers t USING public.mudae_subs s"
            " WHERE t.due_at <= now() AND s.guild_id = t.guild_id AND s.user_id = t.user_id"
            " RETURNING t.guild_id, t.user_id, t.kind, s.channel_id"
        )
        due: dict[tuple[int, int], list[str]] = {}
        for r in rows:
            due.setdefault((r["channel_id"], r["user_id"]), []).append(r["kind"])
        for (channel_id, user_id), kinds in due.items():
            channel = self.bot.get_channel(channel_id)
            if channel is None:
                continue
            with suppress(discord.HTTPException):
                await channel.send(
                    f"<@{user_id}> your Mudae **{'**, **'.join(sorted(kinds))}** "
                    f"{'is' if len(kinds) == 1 else 'are'} back. Type `$tu` to resync.",
                    allowed_mentions=discord.AllowedMentions(users=True),
                )

    @_ping_loop.before_loop
    async def _before_ping(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Mudae(bot))
