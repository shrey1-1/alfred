# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord import Embed, HTTPException
from discord.ext import tasks
from discord.ext.commands import (
    BucketType,
    Cog,
    cooldown,
    is_owner,
)

from bot.slug.compat import log
from bot.slug.compat import Context
from bot.slug.paginator import Paginator
from bot.slug.compat import MixinMeta
from bot.slug.compat import tr, resolve_locale
from bot.slug.compat import CLIENT, COLORS

from cogs.economy.modules.profile.main import ProfileMixin
from cogs.economy.modules.giveaway.helper import (
    assign_participant_role,
    bump_eco_command_count,
    eligibility_reason,
    get_config,
    get_state,
    in_support_guild_with_role,
    is_participating,
    remove_participant_role,
    set_state,
    touch_last_seen,
)


_LOCK_KEY = 0x6917EA9A
_econ = ProfileMixin.econ


_DRAW_NOTE_LABELS = {
    "no_eligible": "nobody met the eligibility requirements",
    "support_unreachable": "support server was unreachable",
    "paused": "giveaway was paused",
}


def _draw_note_label(note: Optional[str]) -> str:
    if not note:
        return "no eligible participants"
    return _DRAW_NOTE_LABELS.get(note, note.replace("_", " "))


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(
    s: str,
) -> datetime:
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)


class GiveawayMixin(MixinMeta):
    @Cog.listener("on_command_completion")
    async def _giveaway_track_eco(
        self,
        ctx: Context,
    ) -> None:
        if not ctx.command:
            return
        cog = ctx.command.cog
        if cog is None or cog.qualified_name != "Economy":
            return
        if ctx.command.qualified_name.startswith("econ giveaway"):
            return
        if ctx.command.qualified_name in ("econ participate", "econ unparticipate"):
            return
        try:
            await bump_eco_command_count(self.bot, ctx.author.id)
            if await is_participating(self.bot, ctx.author.id):
                await touch_last_seen(self.bot, ctx.author.id)
        except Exception as exc:
            log.debug("[giveaway] tracker bump failed: %s", exc)

    def _giveaway_start(
        self,
    ) -> None:
        if CLIENT.SUPPORT_GUILD_ID is None:
            return  # no support server to hold the draws in (it errored every 30s)
        if self.bot.cluster_id == 0 and not self._giveaway_loop.is_running():
            self._giveaway_loop.start()

    def _giveaway_stop(
        self,
    ) -> None:
        with suppress(Exception):
            self._giveaway_loop.cancel()

    @tasks.loop(seconds=30.0)
    async def _giveaway_loop(
        self,
    ) -> None:
        try:
            await self._maybe_draw()
        except Exception as exc:
            log.warning("[giveaway] draw tick failed: %s", exc, exc_info=True)

    @_giveaway_loop.before_loop
    async def _giveaway_loop_before(
        self,
    ) -> None:
        await self.bot.wait_until_ready()

    async def _maybe_draw(
        self,
    ) -> None:
        cfg = await get_config(self.bot)
        if not isinstance(cfg, dict):
            cfg = {}
        if cfg.get("paused"):
            return

        sched = await get_state(self.bot, "schedule")
        if not isinstance(sched, dict):
            sched = {}
        next_at_raw = sched.get("next_draw_at")
        if not next_at_raw:
            await self._reschedule(cfg)
            return

        next_at = _parse_dt(next_at_raw) if isinstance(next_at_raw, str) else next_at_raw
        if next_at.tzinfo is None:
            next_at = next_at.replace(tzinfo=timezone.utc)
        if next_at > _now_utc():
            return

        async with self.bot.db.acquire() as conn:
            got = await conn.fetchval(
                "SELECT pg_try_advisory_lock($1)",
                _LOCK_KEY,
            )
            if not got:
                return
            try:
                sched_now = await get_state(self.bot, "schedule")
                if not isinstance(sched_now, dict):
                    sched_now = {}
                next_now_raw = sched_now.get("next_draw_at")
                if not next_now_raw:
                    return
                next_now = _parse_dt(next_now_raw)
                if next_now.tzinfo is None:
                    next_now = next_now.replace(tzinfo=timezone.utc)
                if next_now > _now_utc():
                    return
                await self._do_draw(cfg)
                await self._reschedule(cfg)
            finally:
                with suppress(Exception):
                    await conn.execute(
                        "SELECT pg_advisory_unlock($1)",
                        _LOCK_KEY,
                    )

    async def _reschedule(
        self,
        cfg: dict,
    ) -> None:
        interval = int(cfg.get("interval_hours", 12))
        next_at = _now_utc() + timedelta(hours=interval)
        sched = await get_state(self.bot, "schedule")
        if not isinstance(sched, dict):
            sched = {}
        sched["next_draw_at"] = next_at.isoformat()
        await set_state(self.bot, "schedule", sched)

    async def _do_draw(
        self,
        cfg: dict,
    ) -> None:
        prize = int(cfg.get("prize", 50000))
        cooldown_hours = int(cfg.get("win_cooldown_hours", 12))
        min_age = int(cfg.get("min_account_age_days", 7))
        min_used = int(cfg.get("min_eco_commands", 10))

        guild = self.bot.get_guild(CLIENT.SUPPORT_GUILD_ID)
        role = guild.get_role(CLIENT.SUPPORT_PARTICIPANT_ROLE_ID) if guild else None
        if guild is None or role is None:
            await self._record_draw(0, prize, None, "support_unreachable")
            return

        member_ids_with_role = {m.id for m in role.members}

        rows = await self.bot.db.fetch(
            """
            SELECT p.user_id
            FROM giveaway.participants p
            JOIN economy.users u ON u.user_id = p.user_id
            WHERE p.opted_out = FALSE
              AND (p.last_won_at IS NULL OR p.last_won_at < NOW() - ($1 || ' hours')::interval)
              AND u.eco_commands_used >= $2
            """,
            str(cooldown_hours),
            min_used,
        )

        eligible: list[int] = []
        for r in rows:
            uid = int(r["user_id"])
            if uid not in member_ids_with_role:
                continue
            user = self.bot.get_user(uid) or guild.get_member(uid)
            if user is None:
                continue
            account_age_days = (_now_utc() - user.created_at).days
            if account_age_days < min_age:
                continue
            eligible.append(uid)

        pool_size = len(eligible)
        if pool_size == 0:
            await self._record_draw(0, prize, None, "no_eligible")
            return

        import random as _rand

        winner_id = _rand.choice(eligible)

        await self.bot.db.execute(
            "UPDATE economy.users SET wallet = wallet + $2 WHERE user_id = $1",
            winner_id,
            prize,
        )
        await self.bot.db.execute(
            "UPDATE giveaway.participants "
            "SET last_won_at = NOW(), win_count = win_count + 1 "
            "WHERE user_id = $1",
            winner_id,
        )

        notify_status = await self._notify_giveaway_winner(winner_id, prize, pool_size)
        await self._record_draw(pool_size, prize, winner_id, notify_status)

    async def _notify_giveaway_winner(
        self,
        winner_id: int,
        prize: int,
        pool_size: int,
    ) -> str:
        winner = self.bot.get_user(winner_id)
        if winner is None:
            with suppress(HTTPException):
                winner = await self.bot.fetch_user(winner_id)

        dm_ok = False
        if winner is not None:
            winner_locale = await resolve_locale(self.bot, user_id=winner_id)
            try:
                await winner.send(
                    embed=Embed(
                        title=await tr(
                            "cogs.eco.giveaway.winner_dm_title",
                            locale=winner_locale,
                        ),
                        description=await tr(
                            "cogs.eco.giveaway.winner_dm",
                            locale=winner_locale,
                            prize=prize,
                            pool_size=pool_size,
                        ),
                        color=COLORS.APPROVE,
                    )
                )
                dm_ok = True
            except HTTPException:
                dm_ok = False

        channel = self.bot.get_channel(CLIENT.SUPPORT_GIVEAWAY_CHANNEL_ID)
        if channel is None:
            with suppress(Exception):
                channel = await self.bot.fetch_channel(CLIENT.SUPPORT_GIVEAWAY_CHANNEL_ID)
        if channel is not None:
            mention = f"<@{winner_id}>"
            channel_locale = await resolve_locale(
                self.bot,
                guild_id=CLIENT.SUPPORT_GUILD_ID,
            )
            embed = Embed(
                title=await tr(
                    "cogs.eco.giveaway.winner_announcement_title",
                    locale=channel_locale,
                ),
                description=await tr(
                    "cogs.eco.giveaway.winner_announcement",
                    locale=channel_locale,
                    winner_mention=mention,
                    prize=prize,
                    pool_size=pool_size,
                ),
                color=COLORS.APPROVE,
            )
            with suppress(HTTPException):
                await channel.send(content=mention, embed=embed)

        return "dm_ok" if dm_ok else "dm_failed"

    async def _record_draw(
        self,
        pool_size: int,
        prize: int,
        winner_id: Optional[int],
        notify_status: Optional[str],
        notes: Optional[str] = None,
    ) -> None:
        await self.bot.db.execute(
            "INSERT INTO giveaway.history "
            "(prize, participants_pool, winner_id, notes, notify_status) "
            "VALUES ($1, $2, $3, $4, $5)",
            prize,
            pool_size,
            winner_id,
            notes,
            notify_status,
        )

    @_econ.command(
        name="participate",
        description="Opt into the support-server giveaway.",
    )
    @cooldown(1, 60.0, BucketType.user)
    async def econ_participate(
        self,
        ctx: Context,
    ) -> None:
        if ctx.guild is None or ctx.guild.id != CLIENT.SUPPORT_GUILD_ID:
            view = discord.ui.View()
            view.add_item(
                discord.ui.Button(
                    label=await ctx.tr("cogs.eco.giveaway.support_server_button"),
                    url=CLIENT.SUPPORT_URL,
                    style=discord.ButtonStyle.link,
                )
            )
            if not isinstance(ctx.settings, dict) or not ctx.settings:
                await ctx.load_settings()
            embed = Embed(
                color=ctx.color,
                description=(
                    f"{ctx._emoji('warn')} {ctx.author.mention}: "
                    f"{await ctx.tr('cogs.eco.giveaway.run_in_support')}"
                ),
            )
            return await ctx.send(embed=embed, view=view)
        reason = await eligibility_reason(self.bot, ctx.author)
        if reason:
            return await ctx.warn(reason)
        ok, msg = await assign_participant_role(self.bot, ctx.author.id)
        if not ok:
            return await ctx.warn(msg)
        await self.bot.db.execute(
            "INSERT INTO giveaway.participants (user_id) VALUES ($1) "
            "ON CONFLICT (user_id) DO UPDATE "
            "SET opted_out = FALSE, last_seen_at = NOW()",
            ctx.author.id,
        )
        cfg = await get_config(self.bot)
        prize = int(cfg.get("prize", 50000))
        interval = int(cfg.get("interval_hours", 12))
        return await ctx.approve(
            await ctx.tr(
                "cogs.eco.giveaway.entered",
                prize=prize,
                interval=interval,
                channel_id=CLIENT.SUPPORT_GIVEAWAY_CHANNEL_ID,
            )
        )

    @_econ.command(
        name="unparticipate",
        description="Opt out of the support-server giveaway.",
    )
    @cooldown(1, 30.0, BucketType.user)
    async def econ_unparticipate(
        self,
        ctx: Context,
    ) -> None:
        result = await self.bot.db.execute(
            "UPDATE giveaway.participants SET opted_out = TRUE WHERE user_id = $1",
            ctx.author.id,
        )
        if result == "UPDATE 0":
            return await ctx.warn(await ctx.tr("cogs.eco.giveaway.not_entered"))
        await remove_participant_role(self.bot, ctx.author.id)
        return await ctx.approve(await ctx.tr("cogs.eco.giveaway.opted_out"))

    @_econ.group(
        name="giveaway",
        description="Show giveaway status.",
        invoke_without_command=True,
    )
    async def econ_giveaway(
        self,
        ctx: Context,
    ) -> None:
        cfg = await get_config(self.bot)
        sched = await get_state(self.bot, "schedule") or {}
        next_at_raw = sched.get("next_draw_at")
        next_dt = _parse_dt(next_at_raw) if isinstance(next_at_raw, str) and next_at_raw else None

        pool = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM giveaway.participants WHERE opted_out = FALSE"
            )
            or 0
        )
        last_winner = await self.bot.db.fetchrow(
            "SELECT winner_id, prize, drawn_at, notes FROM giveaway.history "
            "ORDER BY drawn_at DESC LIMIT 1"
        )
        my_state = await self.bot.db.fetchrow(
            "SELECT joined_at, last_won_at, win_count, opted_out "
            "FROM giveaway.participants WHERE user_id = $1",
            ctx.author.id,
        )

        lines: list[str] = []
        if cfg.get("paused"):
            lines.append(await ctx.tr("cogs.eco.giveaway.status_paused"))
        elif next_dt is not None:
            lines.append(
                await ctx.tr(
                    "cogs.eco.giveaway.status_next_draw", timestamp=int(next_dt.timestamp())
                )
            )
        lines.append(
            await ctx.tr("cogs.eco.giveaway.status_prize", prize=int(cfg.get("prize", 50000)))
        )
        lines.append(await ctx.tr("cogs.eco.giveaway.status_pool", pool=pool))

        if my_state is None:
            lines.append(await ctx.tr("cogs.eco.giveaway.status_not_entered"))
        elif my_state["opted_out"]:
            lines.append(await ctx.tr("cogs.eco.giveaway.status_opted_out"))
        else:
            wc = int(my_state["win_count"] or 0)
            lines.append(await ctx.tr("cogs.eco.giveaway.status_entered", win_count=wc))

        if last_winner and last_winner["winner_id"]:
            lines.append(
                await ctx.tr(
                    "cogs.eco.giveaway.status_last_winner",
                    winner_id=last_winner["winner_id"],
                    prize=int(last_winner["prize"]),
                    timestamp=int(last_winner["drawn_at"].timestamp()),
                )
            )
        elif last_winner:
            lines.append(
                await ctx.tr(
                    "cogs.eco.giveaway.status_last_skipped",
                    note=_draw_note_label(last_winner["notes"]),
                )
            )

        embed = Embed(
            title=await ctx.tr("cogs.eco.giveaway.status_title"),
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        view = discord.ui.View()
        view.add_item(
            discord.ui.Button(
                label=await ctx.tr("cogs.eco.giveaway.support_server_button"),
                url=CLIENT.SUPPORT_URL,
                style=discord.ButtonStyle.link,
            )
        )
        await ctx.send(embed=embed, view=view)

    @econ_giveaway.command(
        name="history",
        description="Recent giveaway draws (paginated).",
    )
    async def econ_giveaway_history(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT drawn_at, winner_id, prize, participants_pool, notes "
            "FROM giveaway.history ORDER BY drawn_at DESC LIMIT 200"
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.eco.giveaway.no_draws_yet"))
        lines: list[str] = []
        for r in rows:
            ts = int(r["drawn_at"].timestamp())
            if r["winner_id"]:
                lines.append(
                    await ctx.tr(
                        "cogs.eco.giveaway.history_entry_won",
                        timestamp=ts,
                        winner_id=r["winner_id"],
                        prize=int(r["prize"]),
                        pool=int(r["participants_pool"]),
                    )
                )
            else:
                lines.append(
                    await ctx.tr(
                        "cogs.eco.giveaway.history_entry_skipped",
                        timestamp=ts,
                        note=_draw_note_label(r["notes"]),
                        pool=int(r["participants_pool"]),
                    )
                )
        per_page = 10
        embeds: list[Embed] = []
        total_pages = -(-len(lines) // per_page)
        for i in range(0, len(lines), per_page):
            embed = Embed(
                title=await ctx.tr("cogs.eco.giveaway.history_title"),
                description="\n".join(lines[i : i + per_page]),
                color=COLORS.NEUTRAL,
            )
            embed.set_footer(
                text=await ctx.tr(
                    "cogs.eco.giveaway.history_footer",
                    page=i // per_page + 1,
                    total_pages=total_pages,
                    total=len(lines),
                )
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()

    @econ_giveaway.command(
        name="pause",
        description="Pause the giveaway loop. Bot owner only.",
    )
    @is_owner()
    async def econ_giveaway_pause(
        self,
        ctx: Context,
    ) -> None:
        cfg = await get_config(self.bot)
        cfg["paused"] = True
        await set_state(self.bot, "config", cfg)
        await ctx.approve(await ctx.tr("cogs.eco.giveaway.paused"))

    @econ_giveaway.command(
        name="resume",
        description="Resume the giveaway loop. Bot owner only.",
    )
    @is_owner()
    async def econ_giveaway_resume(
        self,
        ctx: Context,
    ) -> None:
        cfg = await get_config(self.bot)
        cfg["paused"] = False
        await set_state(self.bot, "config", cfg)
        await self._reschedule(cfg)
        await ctx.approve(await ctx.tr("cogs.eco.giveaway.resumed"))

    @econ_giveaway.command(
        name="force-draw",
        description="Run the draw immediately. Bot owner only.",
    )
    @is_owner()
    async def econ_giveaway_force(
        self,
        ctx: Context,
    ) -> None:
        cfg = await get_config(self.bot)
        await self._do_draw(cfg)
        await self._reschedule(cfg)
        await ctx.approve(await ctx.tr("cogs.eco.giveaway.draw_forced"))
