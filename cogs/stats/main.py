# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from bot.slug.compat import log
from discord import Embed, Message, Member
from bot.slug.compat import Slug
from bot.slug.compat import Context
from bot.slug.compat import CompositeMetaClass, MixinMeta
import discord
from discord import Member

from datetime import datetime, timezone, timedelta, date
from discord.ext import tasks
from discord.ext.commands import Cog

from .modules.streaks.main import StreaksMixin
from .modules.activity.main import ActivityMixin
from .modules.messages.main import MessagesMixin
from .modules.voice.main import VoiceMixin
from .modules.charts.main import ChartsMixin
from .modules.leaderboard.main import LeaderboardMixin
from .helpers import HelpersMixin
from .listeners import ListenersMixin


class Statistics(
    StreaksMixin,
    ActivityMixin,
    MessagesMixin,
    VoiceMixin,
    ChartsMixin,
    LeaderboardMixin,
    HelpersMixin,
    ListenersMixin,
    MixinMeta,
    Cog,
    metaclass=CompositeMetaClass,
):
    """Bot and server statistics."""

    def __init__(
        self,
        bot: Slug,
    ):
        self.bot = bot
        self.daily_reset_time = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        ) + timedelta(days=1)
        self.daily_reset.start()
        self._optout_guilds: set[int] = set()
        self._optout_loaded = False
        self._refresh_optout.start()
        self._backfill_guild_names.start()
        self._ignored_channels: dict[int, set[int]] = {}
        self._ignored_roles: dict[int, set[int]] = {}
        self._ignored_users: dict[int, set[int]] = {}
        self._ignored_loaded = False
        self._refresh_ignored.start()
        self._status_snapshot.start()
        self._flush_voice_sessions.start()

        self._member_activity_buf: dict[tuple[int, int, date], dict[str, int]] = {}
        self._member_channel_buf: dict[tuple[int, int, int, date], int] = {}
        self._daily_buf: dict[tuple[int, date], int] = {}
        self._hourly_buf: dict[tuple[int, date, int], int] = {}
        self._member_hourly_buf: dict[tuple[int, int, date, int], int] = {}  # /user heatmap
        self._daily_channels_buf: dict[tuple[int, int, date], int] = {}
        self._hourly_channels_buf: dict[tuple[int, int, date, int], int] = {}
        self._guild_name_buf: dict[int, tuple[str, str | None]] = {}
        self._channel_name_buf: dict[int, tuple[int, str]] = {}
        self._member_name_buf: dict[int, str] = {}
        self._flush_message_stats.start()

    @tasks.loop(hours=24)
    async def daily_reset(self):
        await self.bot.db.execute(
            """DELETE FROM statistics.daily WHERE date < CURRENT_DATE - INTERVAL '60 days'"""
        )

    @daily_reset.before_loop
    async def before_daily_reset(self):
        await discord.utils.sleep_until(self.daily_reset_time)

    @tasks.loop(count=1)
    async def _backfill_guild_names(self):
        for guild in self.bot.guilds:
            icon_hash = guild.icon.key if guild.icon else None
            try:
                await self.bot.db.execute(
                    """INSERT INTO statistics.guild_names (guild_id, name, icon, updated_at)
                       VALUES ($1, $2, $3, NOW())
                       ON CONFLICT (guild_id) DO UPDATE
                       SET name = EXCLUDED.name, icon = EXCLUDED.icon, updated_at = NOW()""",
                    guild.id,
                    guild.name,
                    icon_hash,
                )
            except Exception:
                pass

    @_backfill_guild_names.before_loop
    async def _before_backfill(self):
        await self.bot.wait_until_ready()

    @tasks.loop(minutes=10)
    async def _refresh_optout(self):
        rows = await self.bot.db.fetch("SELECT guild_id FROM statistics.guild_optout")
        self._optout_guilds = {int(r["guild_id"]) for r in rows}
        self._optout_loaded = True

    @_refresh_optout.before_loop
    async def _before_refresh_optout(self):
        await self.bot.wait_until_ready()

    @tasks.loop(minutes=10)
    async def _refresh_ignored(self):
        try:
            channel_rows = await self.bot.db.fetch(
                "SELECT guild_id, channel_id FROM statistics.ignored_channels"
            )
            role_rows = await self.bot.db.fetch(
                "SELECT guild_id, role_id FROM statistics.ignored_roles"
            )
            user_rows = await self.bot.db.fetch(
                "SELECT guild_id, user_id FROM statistics.ignored_users"
            )
            channels: dict[int, set[int]] = {}
            roles: dict[int, set[int]] = {}
            users: dict[int, set[int]] = {}
            for row in channel_rows:
                channels.setdefault(int(row["guild_id"]), set()).add(int(row["channel_id"]))
            for row in role_rows:
                roles.setdefault(int(row["guild_id"]), set()).add(int(row["role_id"]))
            for row in user_rows:
                users.setdefault(int(row["guild_id"]), set()).add(int(row["user_id"]))
            self._ignored_channels = channels
            self._ignored_roles = roles
            self._ignored_users = users
            self._ignored_loaded = True
        except Exception:
            pass

    @_refresh_ignored.before_loop
    async def _before_refresh_ignored(self):
        await self.bot.wait_until_ready()

    @tasks.loop(minutes=30)
    async def _status_snapshot(self):
        """Snapshot current member status distribution for each guild every 30 min."""
        for guild in self.bot.guilds:
            if self._optout_loaded and guild.id in self._optout_guilds:
                continue
            try:
                online = sum(1 for vc in guild.voice_channels for m in vc.members if not m.bot)
                total = guild.member_count or len(guild.members)
                await self.bot.db.execute(
                    """INSERT INTO statistics.status_snapshots
                       (guild_id, online_count, dnd_count, idle_count, offline_count)
                       VALUES ($1, $2, 0, 0, $3)""",
                    guild.id,
                    online,
                    max(0, total - online),
                )
            except Exception:
                pass

    @_status_snapshot.before_loop
    async def _before_status_snapshot(self):
        await self.bot.wait_until_ready()

    @tasks.loop(hours=1)
    async def _flush_voice_sessions(self):
        """Periodically flush voice seconds for active sessions so stats update in real-time."""
        await self._flush_active_voice_sessions()

    @_flush_voice_sessions.before_loop
    async def _before_flush_voice(self):
        await self.bot.wait_until_ready()
        await self._reconcile_voice_sessions()

    def cog_unload(self):
        self._flush_message_stats.cancel()

    @tasks.loop(seconds=15)
    async def _flush_message_stats(self):
        await self._do_flush_message_stats()

    @_flush_message_stats.before_loop
    async def _before_flush_message_stats(self):
        await self.bot.wait_until_ready()

    async def _do_flush_message_stats(self) -> None:
        member_activity, self._member_activity_buf = self._member_activity_buf, {}
        member_channel, self._member_channel_buf = self._member_channel_buf, {}
        daily, self._daily_buf = self._daily_buf, {}
        hourly, self._hourly_buf = self._hourly_buf, {}
        member_hourly, self._member_hourly_buf = self._member_hourly_buf, {}
        daily_channels, self._daily_channels_buf = self._daily_channels_buf, {}
        hourly_channels, self._hourly_channels_buf = self._hourly_channels_buf, {}
        guild_names, self._guild_name_buf = self._guild_name_buf, {}
        channel_names, self._channel_name_buf = self._channel_name_buf, {}
        member_names, self._member_name_buf = self._member_name_buf, {}

        if member_activity:
            try:
                rows = [
                    (
                        g,
                        u,
                        d,
                        c["messages_sent"],
                        c["messages_text"],
                        c["messages_sticker"],
                        c["messages_gif"],
                        c["messages_emoji"],
                    )
                    for (g, u, d), c in member_activity.items()
                ]
                await self.bot.db.executemany(
                    """INSERT INTO statistics.member_activity
                       (guild_id, user_id, date, messages_sent, messages_text, messages_sticker, messages_gif, messages_emoji)
                       VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                       ON CONFLICT (guild_id, user_id, date) DO UPDATE SET
                           messages_sent = statistics.member_activity.messages_sent + EXCLUDED.messages_sent,
                           messages_text = statistics.member_activity.messages_text + EXCLUDED.messages_text,
                           messages_sticker = statistics.member_activity.messages_sticker + EXCLUDED.messages_sticker,
                           messages_gif = statistics.member_activity.messages_gif + EXCLUDED.messages_gif,
                           messages_emoji = statistics.member_activity.messages_emoji + EXCLUDED.messages_emoji,
                           last_active = NOW()""",
                    rows,
                )
            except Exception:
                log.exception("Failed to flush member_activity stats buffer — re-merging")
                for key, counts in member_activity.items():
                    existing = self._member_activity_buf.setdefault(
                        key,
                        {
                            "messages_sent": 0,
                            "messages_text": 0,
                            "messages_sticker": 0,
                            "messages_gif": 0,
                            "messages_emoji": 0,
                        },
                    )
                    for k in counts:
                        existing[k] = existing.get(k, 0) + counts[k]

        if member_channel:
            try:
                rows = [(g, c, u, d, n) for (g, c, u, d), n in member_channel.items()]
                await self.bot.db.executemany(
                    """INSERT INTO statistics.member_channel_activity
                       (guild_id, channel_id, user_id, date, messages_sent)
                       VALUES ($1, $2, $3, $4, $5)
                       ON CONFLICT (guild_id, channel_id, user_id, date) DO UPDATE
                       SET messages_sent = statistics.member_channel_activity.messages_sent + EXCLUDED.messages_sent""",
                    rows,
                )
            except Exception:
                log.exception("Failed to flush member_channel_activity stats buffer — re-merging")
                for key, n in member_channel.items():
                    self._member_channel_buf[key] = self._member_channel_buf.get(key, 0) + n

        if daily:
            try:
                rows = [(g, d, n) for (g, d), n in daily.items()]
                await self.bot.db.executemany(
                    """INSERT INTO statistics.daily (guild_id, date, messages_sent)
                       VALUES ($1, $2, $3)
                       ON CONFLICT (guild_id, date) DO UPDATE
                       SET messages_sent = statistics.daily.messages_sent + EXCLUDED.messages_sent""",
                    rows,
                )
            except Exception:
                log.exception("Failed to flush daily stats buffer — re-merging")
                for key, n in daily.items():
                    self._daily_buf[key] = self._daily_buf.get(key, 0) + n

        if hourly:
            try:
                rows = [(g, d, h, n) for (g, d, h), n in hourly.items()]
                await self.bot.db.executemany(
                    """INSERT INTO statistics.hourly (guild_id, date, hour, messages_sent)
                       VALUES ($1, $2, $3, $4)
                       ON CONFLICT (guild_id, date, hour) DO UPDATE
                       SET messages_sent = statistics.hourly.messages_sent + EXCLUDED.messages_sent""",
                    rows,
                )
            except Exception:
                log.exception("Failed to flush hourly stats buffer — re-merging")
                for key, n in hourly.items():
                    self._hourly_buf[key] = self._hourly_buf.get(key, 0) + n

        if member_hourly:
            try:
                rows = [(g, u, d, h, n) for (g, u, d, h), n in member_hourly.items()]
                await self.bot.db.executemany(
                    """INSERT INTO statistics.member_hourly (guild_id, user_id, date, hour, messages_sent)
                       VALUES ($1, $2, $3, $4, $5)
                       ON CONFLICT (guild_id, user_id, date, hour) DO UPDATE
                       SET messages_sent = statistics.member_hourly.messages_sent + EXCLUDED.messages_sent""",
                    rows,
                )
            except Exception:
                log.exception("Failed to flush member hourly stats buffer — re-merging")
                for key, n in member_hourly.items():
                    self._member_hourly_buf[key] = self._member_hourly_buf.get(key, 0) + n

        if daily_channels:
            try:
                rows = [(g, c, d, n) for (g, c, d), n in daily_channels.items()]
                await self.bot.db.executemany(
                    """INSERT INTO statistics.daily_channels (guild_id, channel_id, date, messages_sent)
                       VALUES ($1, $2, $3, $4)
                       ON CONFLICT (guild_id, channel_id, date) DO UPDATE
                       SET messages_sent = statistics.daily_channels.messages_sent + EXCLUDED.messages_sent""",
                    rows,
                )
            except Exception:
                log.exception("Failed to flush daily_channels stats buffer — re-merging")
                for key, n in daily_channels.items():
                    self._daily_channels_buf[key] = self._daily_channels_buf.get(key, 0) + n

        if hourly_channels:
            try:
                rows = [(g, c, d, h, n) for (g, c, d, h), n in hourly_channels.items()]
                await self.bot.db.executemany(
                    """INSERT INTO statistics.hourly_channels (guild_id, channel_id, date, hour, messages_sent)
                       VALUES ($1, $2, $3, $4, $5)
                       ON CONFLICT (guild_id, channel_id, date, hour) DO UPDATE
                       SET messages_sent = statistics.hourly_channels.messages_sent + EXCLUDED.messages_sent""",
                    rows,
                )
            except Exception:
                log.exception("Failed to flush hourly_channels stats buffer — re-merging")
                for key, n in hourly_channels.items():
                    self._hourly_channels_buf[key] = self._hourly_channels_buf.get(key, 0) + n

        if guild_names:
            try:
                rows = [(g, name, icon) for g, (name, icon) in guild_names.items()]
                await self.bot.db.executemany(
                    """INSERT INTO statistics.guild_names (guild_id, name, icon, updated_at)
                       VALUES ($1, $2, $3, NOW())
                       ON CONFLICT (guild_id) DO UPDATE
                       SET name = EXCLUDED.name, icon = EXCLUDED.icon, updated_at = NOW()""",
                    rows,
                )
            except Exception:
                log.exception("Failed to flush guild_names buffer")

        if channel_names:
            try:
                rows = [(c, g, name) for c, (g, name) in channel_names.items()]
                await self.bot.db.executemany(
                    """INSERT INTO channels (channel_id, guild_id, name)
                       VALUES ($1, $2, $3)
                       ON CONFLICT (channel_id) DO UPDATE SET name = EXCLUDED.name, updated_at = NOW()""",
                    rows,
                )
            except Exception:
                log.exception("Failed to flush channel name buffer")

        if member_names:
            try:
                rows = [(u, name) for u, name in member_names.items()]
                await self.bot.db.executemany(
                    """INSERT INTO members (user_id, global_name)
                       VALUES ($1, $2)
                       ON CONFLICT (user_id) DO UPDATE SET global_name = EXCLUDED.global_name, updated_at = NOW()""",
                    rows,
                )
            except Exception:
                log.exception("Failed to flush member name buffer")
