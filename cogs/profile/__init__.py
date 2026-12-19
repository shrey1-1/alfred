"""/user: a personal analytics dashboard drawn from the stats and leveling tables.

Tabs and the period are picked from dropdowns under the image; only the member who
opened it can use them. Data comes from `data.load` (cached a minute, so flipping tabs
doesn't re-query) and is drawn by `draw.py` off the event loop.
"""

from __future__ import annotations

import asyncio
import io
import logging
import re
import time
from datetime import UTC, datetime
from typing import Literal

import discord
from discord.ext import commands, tasks

from bot.context import Context
from bot.render import fetch_image

from . import data, draw

log = logging.getLogger("alfred")
Period = Literal["today", "7d", "30d", "90d", "year", "all"]
CACHE_SECONDS = 60
VIEW_TIMEOUT = 300
HEX = re.compile(r"#?([0-9a-fA-F]{6})")


def member_for(joined: datetime | None) -> str:
    if not joined:
        return "—"
    days = (datetime.now(UTC) - joined).days
    years, rest = divmod(days, 365)
    months = rest // 30
    if years:
        return f"{years}y {months}mo"
    if months:
        return f"{months} months"
    return f"{days} days"


def parse_accent(value: str) -> int | None:
    """'#5865f2' or '5865F2' -> int; 'auto' -> None. Raises ValueError otherwise."""
    if value.strip().lower() in ("auto", "none", "reset"):
        return None
    if m := HEX.fullmatch(value.strip()):
        return int(m.group(1), 16)
    raise ValueError(value)


def clean(text: str | None, limit: int) -> str | None:
    """One line of plain text, or None when blank. The image drops emoji itself."""
    if text is None:
        return None
    text = " ".join(text.split())[:limit]
    return text or None


class Dashboard(discord.ui.View):
    def __init__(self, cog: Profile, ctx: Context, member: discord.Member, period: str, tab: str):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.cog, self.ctx, self.member = cog, ctx, member
        self.period, self.tab = period, tab
        self.message: discord.Message | None = None
        self._sync()

    def _sync(self) -> None:
        for opt in self.tab_select.options:
            opt.default = opt.value == self.tab
        for opt in self.period_select.options:
            opt.default = opt.value == self.period
        # these tabs always cover all time / the year, so the period doesn't apply
        self.period_select.disabled = self.tab in ("level", "achievements", "history")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.ctx.author.id:
            return True
        await interaction.response.send_message(
            "Only the person who opened this dashboard can use it. Run `/user view` for your own.",
            ephemeral=True,
        )
        return False

    async def _redraw(self, interaction: discord.Interaction) -> None:
        self._sync()
        await interaction.response.defer()
        file = await self.cog.render(self.ctx.author, self.member, self.period, self.tab)
        await interaction.edit_original_response(attachments=[file], view=self)

    @discord.ui.select(
        placeholder="Section",
        options=[discord.SelectOption(label=label, value=key) for key, label in draw.TABS.items()],
    )
    async def tab_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.tab = select.values[0]
        await self._redraw(interaction)

    @discord.ui.select(
        placeholder="Period",
        options=[
            discord.SelectOption(label=label, value=key) for key, label in data.PERIODS.items()
        ],
    )
    async def period_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.period = select.values[0]
        await self._redraw(interaction)

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class Profile(commands.Cog):
    """Your activity dashboard."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._data: dict[tuple, tuple[float, dict]] = {}
        self._users: dict[int, tuple[float, discord.User]] = {}
        self._snapshot_xp.start()

    async def cog_unload(self) -> None:
        self._snapshot_xp.cancel()

    # --- data --------------------------------------------------------------

    async def _load(self, member: discord.Member, period: str) -> dict:
        key = (member.guild.id, member.id, period)
        now = time.monotonic()
        hit = self._data.get(key)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
        days = (datetime.now(UTC) - member.joined_at).days if member.joined_at else 0
        raw = await data.load(self.bot.db, member.guild.id, member.id, period, days)
        self._data = {k: v for k, v in self._data.items() if now - v[0] < CACHE_SECONDS}
        self._data[key] = (now, raw)
        return raw

    async def _user(self, user_id: int) -> discord.User | None:
        """The full user (banner included), fetched at most every ten minutes."""
        hit = self._users.get(user_id)
        if hit and time.monotonic() - hit[0] < 600:
            return hit[1]
        try:
            user = await self.bot.fetch_user(user_id)
        except discord.HTTPException:
            return None
        self._users[user_id] = (time.monotonic(), user)
        return user

    async def _settings(self, user_id: int) -> dict:
        row = await self.bot.db.fetchrow(
            "SELECT accent, title, bio, private FROM public.user_profile WHERE user_id = $1",
            user_id,
        )
        return dict(row) if row else {"accent": None, "title": None, "bio": None, "private": False}

    async def _info(self, member: discord.Member) -> dict:
        settings = await self._settings(member.id)
        user = await self._user(member.id)
        banner = getattr(member, "guild_banner", None)
        banner = banner or (user.banner if user else None)
        avatar, banner_img = await asyncio.gather(
            fetch_image(member.display_avatar.with_size(256).url),
            fetch_image(banner.with_size(1024).url if banner else None),
        )
        top = member.top_role if member.top_role != member.guild.default_role else None
        accent = settings["accent"]
        return {
            "id": member.id,
            "display_name": member.display_name,
            "username": member.name,
            "avatar": avatar,
            "banner": banner_img,
            "accent": (accent >> 16, accent >> 8 & 255, accent & 255)
            if accent is not None
            else None,
            "title": settings["title"],
            "bio": settings["bio"],
            "created": member.created_at.date(),
            "joined": member.joined_at.date() if member.joined_at else None,
            "member_for": member_for(member.joined_at),
            "top_role": (top.name, top.color.to_rgb() if top.color.value else None)
            if top
            else None,
            "updated": datetime.now(UTC).strftime("%-d %b %Y, %H:%M"),
        }

    @staticmethod
    def _visible(guild: discord.Guild, viewer: discord.Member, rows, key: str):
        """(name, value) for channels the viewer can see; the rest are summed as "Other"."""
        out, hidden = [], 0
        for r in rows:
            ch = guild.get_channel(r["channel_id"])
            if ch is not None and ch.permissions_for(viewer).view_channel:
                out.append((f"#{ch.name}" if key == "n" else ch.name, r[key]))
            else:
                hidden += r[key]
        if hidden:
            out.append(("Other", hidden))
        out.sort(key=lambda kv: kv[0] == "Other")  # keep the order, "Other" last
        return out

    @staticmethod
    def untracked(raw: dict) -> str | None:
        """Why this member's stats must not be shown, or None. Every path that shows
        stats (dashboard, compare) checks this."""
        if raw["opted_out"]:
            return "This server has turned stats tracking off."
        if raw["ignored"]:
            return "This member is excluded from stats tracking here."
        return None

    async def render(
        self, viewer: discord.Member, member: discord.Member, period: str, tab: str
    ) -> discord.File:
        raw, info = await asyncio.gather(self._load(member, period), self._info(member))
        guild = member.guild
        if why := self.untracked(raw):
            png = await asyncio.to_thread(draw.notice, info, "No activity tracked", why)
            return discord.File(io.BytesIO(png), "dashboard.png")
        info["channels"] = self._visible(guild, viewer, raw["channels"], "n")
        info["voice_channels"] = self._visible(guild, viewer, raw["voice"], "seconds")
        if raw["next_role"] and (role := guild.get_role(raw["next_role"]["role_id"])):
            rgb = role.color.to_rgb() if role.color.value else None
            info["next_role"] = (role.name, rgb, raw["next_role"]["level"])
        summary = data.summarize(raw)
        png = await asyncio.to_thread(draw.dashboard, info, raw, summary, tab)
        return discord.File(io.BytesIO(png), "dashboard.png")

    async def _can_view(self, ctx: Context, member: discord.Member) -> bool:
        if member.id == ctx.author.id:
            return True
        if (await self._settings(member.id))["private"]:
            await ctx.warn(f"**{member.display_name}** keeps their dashboard private.")
            return False
        return True

    # --- commands ----------------------------------------------------------

    @commands.hybrid_group(
        name="user",
        aliases=["u"],
        fallback="view",
        invoke_without_command=True,
        brief="@member",
        description="Your activity dashboard: messages, voice, level, ranks and badges. "
        "Pick a section and period from the menus under it.",
    )
    @commands.guild_only()
    async def user(
        self, ctx: Context, member: discord.Member | None = None, period: Period = "30d"
    ):
        member = member or ctx.author
        if member.bot:
            return await ctx.warn("Bots don't have a dashboard.")
        if not await self._can_view(ctx, member):
            return
        await ctx.defer()
        view = Dashboard(self, ctx, member, period, "overview")
        file = await self.render(ctx.author, member, period, "overview")
        view.message = await ctx.send(file=file, view=view)

    @user.command(
        name="compare",
        brief="@member",
        description="Put your activity next to another member's.",
    )
    @commands.guild_only()
    async def compare(
        self,
        ctx: Context,
        member: discord.Member,
        other: discord.Member | None = None,
        period: Period = "30d",
    ):
        other = other or ctx.author
        if member.id == other.id:
            return await ctx.warn("Pick two different members.")
        if member.bot or other.bot:
            return await ctx.warn("Bots don't have a dashboard.")
        for m in (member, other):
            if not await self._can_view(ctx, m):
                return
        await ctx.defer()
        (ra, ia), (rb, ib) = await asyncio.gather(
            asyncio.gather(self._load(other, period), self._info(other)),
            asyncio.gather(self._load(member, period), self._info(member)),
        )
        for who, raw in ((other, ra), (member, rb)):
            if why := self.untracked(raw):
                return await ctx.warn(f"Can't compare **{who.display_name}**: {why}")
        sa, sb = data.summarize(ra), data.summarize(rb)
        ia["period_label"] = data.PERIODS[period]

        def earned(s):
            return sum(a["earned"] for a in s["achievements"])

        rows = [
            ("Messages", sa["messages"]["period"], sb["messages"]["period"], draw.num),
            ("Voice time", sa["voice"]["period"], sb["voice"]["period"], draw.hours),
            ("Level", sa["level"]["level"], sb["level"]["level"], draw.num),
            ("Total XP", sa["level"]["total_xp"], sb["level"]["total_xp"], draw.num),
            (
                "Current streak",
                sa["streak"]["current"],
                sb["streak"]["current"],
                lambda n: f"{n:.0f}d",
            ),
            ("Badges", earned(sa), earned(sb), draw.num),
        ]
        png = await asyncio.to_thread(draw.compare, ia, ib, rows)
        await ctx.send(file=discord.File(io.BytesIO(png), "compare.png"))

    @user.command(
        name="customize",
        brief="#5865f2",
        description="Set your dashboard's accent colour (hex, or `auto` to take it from "
        "your avatar), a short title and a bio. Leave a field out to keep it.",
    )
    async def customize(
        self,
        ctx: Context,
        accent: str | None = None,
        title: str | None = None,
        *,
        bio: str | None = None,
    ):
        current = await self._settings(ctx.author.id)
        if accent is None and title is None and bio is None:
            shown = f"#{current['accent']:06x}" if current["accent"] is not None else "auto"
            return await ctx.neutral(
                f"Accent **{shown}** · title **{current['title'] or 'none'}** · "
                f"bio **{current['bio'] or 'none'}**",
            )
        try:
            new_accent = parse_accent(accent) if accent is not None else current["accent"]
        except ValueError:
            return await ctx.warn("Give the accent as a hex colour like `#5865f2`, or `auto`.")
        new_title = clean(title, 40) if title is not None else current["title"]
        new_bio = clean(bio, 120) if bio is not None else current["bio"]
        if title is not None and title.strip().lower() in ("none", "reset"):
            new_title = None
        if bio is not None and bio.strip().lower() in ("none", "reset"):
            new_bio = None
        await self.bot.db.execute(
            """INSERT INTO public.user_profile (user_id, accent, title, bio)
               VALUES ($1, $2, $3, $4)
               ON CONFLICT (user_id) DO UPDATE
               SET accent = $2, title = $3, bio = $4, updated_at = NOW()""",
            ctx.author.id,
            new_accent,
            new_title,
            new_bio,
        )
        await ctx.approve("Dashboard updated. Open it with `/user view`.")

    @user.command(
        name="privacy",
        brief="private",
        description="`private`: only you can open your dashboard or compare with it. "
        "`public`: anyone in the server can.",
    )
    async def privacy(self, ctx: Context, mode: Literal["public", "private"] | None = None):
        if mode is None:
            private = (await self._settings(ctx.author.id))["private"]
            return await ctx.neutral(f"Your dashboard is **{'private' if private else 'public'}**.")
        await self.bot.db.execute(
            """INSERT INTO public.user_profile (user_id, private) VALUES ($1, $2)
               ON CONFLICT (user_id) DO UPDATE SET private = $2, updated_at = NOW()""",
            ctx.author.id,
            mode == "private",
        )
        await ctx.approve(f"Your dashboard is now **{mode}**.")

    # --- XP history --------------------------------------------------------

    @tasks.loop(hours=1)
    async def _snapshot_xp(self) -> None:
        """Today's XP for every member whose XP changed lately (resets included), plus a
        first baseline row for anyone who has none yet."""
        try:
            await self.bot.db.execute(
                """INSERT INTO level.history (guild_id, user_id, date, total_xp, voice_total_xp)
                   SELECT guild_id, user_id, (NOW() AT TIME ZONE 'UTC')::date,
                          total_xp, voice_total_xp
                   FROM level.member m
                   WHERE updated_at >= NOW() - INTERVAL '2 hours'
                      OR NOT EXISTS (SELECT 1 FROM level.history h
                                     WHERE h.guild_id = m.guild_id AND h.user_id = m.user_id)
                   ON CONFLICT (guild_id, user_id, date) DO UPDATE
                   SET total_xp = EXCLUDED.total_xp, voice_total_xp = EXCLUDED.voice_total_xp"""
            )
        except Exception:
            log.exception("XP history snapshot failed")

    @_snapshot_xp.before_loop
    async def _before_snapshot(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Profile(bot))
