# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
import re
from discord import Reaction
from discord.ext.commands import Cog
import discord
from discord import Message, Member

from bot.slug.compat import log
from datetime import datetime, timezone
from bot.slug.compat import FILTER_EMOJI
from cogs.stats.modules.streaks.helpers import process_streak_message

_GIF_DOMAIN_RE = re.compile(
    r"^(https?://)?(www\.)?"
    r"(tenor\.com|giphy\.com|media\.giphy\.com|media\.tenor\.com|c\.tenor\.com|klipy\.com|gfycat\.com)"
    r"/\S+$",
    re.IGNORECASE,
)
_GIF_EXT_RE = re.compile(r"^(https?://)?\S+\.gif(\?\S*)?$", re.IGNORECASE)


def _classify_message(message: Message) -> str:
    if message.stickers:
        return "sticker"
    for att in message.attachments:
        if att.filename.lower().endswith(".gif"):
            return "gif"
        if att.content_type and "gif" in att.content_type.lower():
            return "gif"
    content = message.content.strip()
    if content and (_GIF_DOMAIN_RE.match(content) or _GIF_EXT_RE.match(content)):
        return "gif"
    for embed in message.embeds:
        if embed.type in ("gifv", "image") and _GIF_DOMAIN_RE.match(embed.url or ""):
            return "gif"
    if content:
        stripped = FILTER_EMOJI.sub("", content).strip()
        if not stripped:
            return "emoji"
    return "text"


def _channel_is_locked(channel) -> bool:
    guild = getattr(channel, "guild", None)
    if channel is None or guild is None:
        return False
    overwrite = channel.overwrites_for(guild.default_role)
    return overwrite.connect is False


class ListenersMixin:
    # from slug events/message/message.py: slug counted streaks in its general message
    # handler, which Alfred doesn't have, so the hook lives with the rest of stats.
    @Cog.listener("on_message")
    async def streak_listener(self, message: Message) -> None:
        if not message.guild or message.author.bot:
            return
        await process_streak_message(self.bot, message)

    @Cog.listener()
    async def on_message(
        self,
        message: Message,
    ):
        if message.author.bot or not message.guild:
            return

        guild_id = message.guild.id

        if self._optout_loaded and guild_id in self._optout_guilds:
            return

        if self._ignored_loaded and self._is_ignored_member(message.author):
            return

        if self._is_ignored(guild_id, message.channel):
            return

        self._buffer_message_stats(message)

    def _buffer_message_stats(self, message: Message) -> None:
        guild_id = message.guild.id
        user_id = message.author.id
        channel_id = getattr(message.channel, "parent_id", None) or message.channel.id
        now = datetime.now(timezone.utc)
        today = now.date()
        hour = now.hour

        msg_type = _classify_message(message)
        type_col = {
            "text": "messages_text",
            "sticker": "messages_sticker",
            "gif": "messages_gif",
            "emoji": "messages_emoji",
        }[msg_type]

        counts = self._member_activity_buf.setdefault(
            (guild_id, user_id, today),
            {
                "messages_sent": 0,
                "messages_text": 0,
                "messages_sticker": 0,
                "messages_gif": 0,
                "messages_emoji": 0,
            },
        )
        counts["messages_sent"] += 1
        counts[type_col] += 1

        mc_key = (guild_id, channel_id, user_id, today)
        self._member_channel_buf[mc_key] = self._member_channel_buf.get(mc_key, 0) + 1

        d_key = (guild_id, today)
        self._daily_buf[d_key] = self._daily_buf.get(d_key, 0) + 1

        h_key = (guild_id, today, hour)
        self._hourly_buf[h_key] = self._hourly_buf.get(h_key, 0) + 1

        mh_key = (guild_id, user_id, today, hour)
        self._member_hourly_buf[mh_key] = self._member_hourly_buf.get(mh_key, 0) + 1

        dc_key = (guild_id, channel_id, today)
        self._daily_channels_buf[dc_key] = self._daily_channels_buf.get(dc_key, 0) + 1

        hc_key = (guild_id, channel_id, today, hour)
        self._hourly_channels_buf[hc_key] = self._hourly_channels_buf.get(hc_key, 0) + 1

        icon_hash = message.guild.icon.key if message.guild.icon else None
        self._guild_name_buf[guild_id] = (message.guild.name, icon_hash)

        channel_obj = getattr(message.channel, "parent", None) or message.channel
        if getattr(channel_obj, "name", None):
            self._channel_name_buf[channel_id] = (guild_id, channel_obj.name)

        self._member_name_buf[user_id] = message.author.global_name or message.author.name

    async def _flush_voice_bucket(self, session: dict, now: datetime) -> int:
        ref_time = session["last_flushed_at"] or session["join_time"]
        elapsed = int((now - ref_time).total_seconds())
        if elapsed <= 0:
            return elapsed

        guild_id = int(session["guild_id"])
        user_id = int(session["user_id"])

        await self.bot.db.execute(
            """INSERT INTO statistics.daily (guild_id, date, voice_seconds)
            VALUES ($1, CURRENT_DATE, $2)
            ON CONFLICT (guild_id, date) DO UPDATE
            SET voice_seconds = statistics.daily.voice_seconds + $2""",
            guild_id,
            elapsed,
        )

        await self.bot.db.execute(
            """INSERT INTO statistics.hourly (guild_id, date, hour, voice_seconds)
            VALUES ($1, CURRENT_DATE, EXTRACT(HOUR FROM NOW() AT TIME ZONE 'UTC')::SMALLINT, $2)
            ON CONFLICT (guild_id, date, hour) DO UPDATE
            SET voice_seconds = statistics.hourly.voice_seconds + $2""",
            guild_id,
            elapsed,
        )

        is_locked = bool(session.get("is_locked"))
        muted_add = elapsed if session.get("is_muted") else 0
        deafened_add = elapsed if session.get("is_deafened") else 0
        afk_add = elapsed if session.get("is_afk") else 0
        locked_add = elapsed if is_locked else 0
        unlocked_add = elapsed if not is_locked else 0

        await self.bot.db.execute(
            """INSERT INTO statistics.member_activity
            (guild_id, user_id, date, voice_seconds, voice_muted_seconds, voice_deafened_seconds,
             voice_afk_seconds, voice_locked_seconds, voice_unlocked_seconds)
            VALUES ($1, $2, CURRENT_DATE, $3, $4, $5, $6, $7, $8)
            ON CONFLICT (guild_id, user_id, date) DO UPDATE
            SET voice_seconds = statistics.member_activity.voice_seconds + $3,
                voice_muted_seconds = statistics.member_activity.voice_muted_seconds + $4,
                voice_deafened_seconds = statistics.member_activity.voice_deafened_seconds + $5,
                voice_afk_seconds = statistics.member_activity.voice_afk_seconds + $6,
                voice_locked_seconds = statistics.member_activity.voice_locked_seconds + $7,
                voice_unlocked_seconds = statistics.member_activity.voice_unlocked_seconds + $8,
                last_active = NOW()""",
            guild_id,
            user_id,
            elapsed,
            muted_add,
            deafened_add,
            afk_add,
            locked_add,
            unlocked_add,
        )

        return elapsed

    async def _get_active_session(self, guild_id: int, user_id: int):
        return await self.bot.db.fetchrow(
            """SELECT id, channel_id, join_time, last_flushed_at, is_muted, is_deafened, is_afk, is_locked
            FROM statistics.voice_sessions
            WHERE guild_id = $1 AND user_id = $2 AND leave_time IS NULL
            ORDER BY join_time DESC LIMIT 1""",
            guild_id,
            user_id,
        )

    async def _close_session(self, session, guild_id: int, user_id: int, now: datetime):
        session_dict = dict(session)
        session_dict["guild_id"] = guild_id
        session_dict["user_id"] = user_id
        await self._flush_voice_bucket(session_dict, now)
        await self.bot.db.execute(
            """UPDATE statistics.voice_sessions
            SET leave_time = $1,
                duration_seconds = GREATEST(0, EXTRACT(EPOCH FROM ($1 - join_time))::INT)
            WHERE id = $2""",
            now,
            session["id"],
        )

    async def _close_stale_session(self, session):
        """Close a session whose end was never observed; credit nothing past the last flush."""
        await self.bot.db.execute(
            """UPDATE statistics.voice_sessions
            SET leave_time = COALESCE(last_flushed_at, join_time),
                duration_seconds = GREATEST(0, EXTRACT(EPOCH FROM (
                    COALESCE(last_flushed_at, join_time) - join_time))::INT)
            WHERE id = $1""",
            session["id"],
        )

    async def _close_stale_sessions_for(self, guild_id: int, user_id: int):
        rows = await self.bot.db.fetch(
            """SELECT id FROM statistics.voice_sessions
            WHERE guild_id = $1 AND user_id = $2 AND leave_time IS NULL""",
            guild_id,
            user_id,
        )
        for row in rows:
            await self._close_stale_session(row)

    async def _open_session(
        self,
        guild_id: int,
        channel,
        user_id: int,
        now: datetime,
        *,
        is_muted: bool,
        is_deafened: bool,
        is_afk: bool,
    ):
        is_locked = _channel_is_locked(channel)
        await self.bot.db.execute(
            """INSERT INTO statistics.voice_sessions
            (guild_id, channel_id, user_id, join_time, last_flushed_at, is_muted, is_deafened, is_afk, is_locked)
            VALUES ($1, $2, $3, $4, $4, $5, $6, $7, $8)""",
            guild_id,
            channel.id,
            user_id,
            now,
            is_muted,
            is_deafened,
            is_afk,
            is_locked,
        )

    @Cog.listener()
    async def on_voice_state_update(
        self,
        member,
        before,
        after,
    ):
        if member.bot:
            return

        guild_id = member.guild.id
        user_id = member.id

        if self._optout_loaded and guild_id in self._optout_guilds:
            return
        if self._ignored_loaded and self._is_ignored_member(member):
            return

        before_channel = before.channel
        after_channel = after.channel
        now = datetime.now(timezone.utc)

        await self.bot.db.execute(
            """INSERT INTO members (user_id, global_name) VALUES ($1, $2)
            ON CONFLICT (user_id) DO UPDATE SET global_name = $2, updated_at = NOW()""",
            user_id,
            member.global_name or member.name,
        )

        if before_channel is None and after_channel is not None:
            if self._is_ignored(guild_id, after_channel):
                return
            if after_channel.name:
                await self.bot.db.execute(
                    """INSERT INTO channels (channel_id, guild_id, name) VALUES ($1, $2, $3)
                    ON CONFLICT (channel_id) DO UPDATE SET name = $3, updated_at = NOW()""",
                    after_channel.id,
                    guild_id,
                    after_channel.name,
                )

            await self._close_stale_sessions_for(guild_id, user_id)

            await self._open_session(
                guild_id,
                after_channel,
                user_id,
                now,
                is_muted=after.mute,
                is_deafened=after.deaf,
                is_afk=after.afk,
            )

        elif before_channel is not None and after_channel is None:
            session = await self._get_active_session(guild_id, user_id)
            if session:
                await self._close_session(session, guild_id, user_id, now)

        elif (
            before_channel is not None
            and after_channel is not None
            and before_channel.id != after_channel.id
        ):
            session = await self._get_active_session(guild_id, user_id)
            if session:
                await self._close_session(session, guild_id, user_id, now)
            if not self._is_ignored(guild_id, after_channel):
                if after_channel.name:
                    await self.bot.db.execute(
                        """INSERT INTO channels (channel_id, guild_id, name) VALUES ($1, $2, $3)
                        ON CONFLICT (channel_id) DO UPDATE SET name = $3, updated_at = NOW()""",
                        after_channel.id,
                        guild_id,
                        after_channel.name,
                    )
                await self._open_session(
                    guild_id,
                    after_channel,
                    user_id,
                    now,
                    is_muted=after.mute,
                    is_deafened=after.deaf,
                    is_afk=after.afk,
                )

        elif (
            before_channel is not None
            and after_channel is not None
            and before_channel.id == after_channel.id
            and (before.mute != after.mute or before.deaf != after.deaf or before.afk != after.afk)
        ):
            session = await self._get_active_session(guild_id, user_id)
            if session:
                session_dict = dict(session)
                session_dict["guild_id"] = guild_id
                session_dict["user_id"] = user_id
                await self._flush_voice_bucket(session_dict, now)
                await self.bot.db.execute(
                    """UPDATE statistics.voice_sessions
                    SET is_muted = $1, is_deafened = $2, is_afk = $3, last_flushed_at = $4
                    WHERE id = $5""",
                    after.mute,
                    after.deaf,
                    after.afk,
                    now,
                    session["id"],
                )

    async def _reconcile_voice_sessions(self):
        now = datetime.now(timezone.utc)
        rows = await self.bot.db.fetch(
            """SELECT id, guild_id, user_id FROM statistics.voice_sessions
            WHERE leave_time IS NULL"""
        )
        for row in rows:
            try:
                guild = self.bot.get_guild(int(row["guild_id"]))
                if guild is None:
                    continue
                member = guild.get_member(int(row["user_id"]))
                if member is None or member.voice is None or member.voice.channel is None:
                    await self._close_stale_session(row)
                else:
                    await self.bot.db.execute(
                        """UPDATE statistics.voice_sessions
                        SET last_flushed_at = $1 WHERE id = $2""",
                        now,
                        row["id"],
                    )
            except Exception:
                pass

    async def _flush_active_voice_sessions(self):
        """Flush accumulated voice seconds for all active (ongoing) sessions."""
        now = datetime.now(timezone.utc)
        active_sessions = await self.bot.db.fetch(
            """SELECT id, guild_id, user_id, channel_id, join_time, last_flushed_at,
                      is_muted, is_deafened, is_afk, is_locked
            FROM statistics.voice_sessions
            WHERE leave_time IS NULL"""
        )

        by_user: dict[int, list] = {}
        for session in active_sessions:
            by_user.setdefault(int(session["user_id"]), []).append(session)

        for user_id, sessions in by_user.items():
            try:
                mine = [
                    session
                    for session in sessions
                    if self.bot.get_guild(int(session["guild_id"])) is not None
                ]
                if not mine:
                    continue

                live = None
                for session in mine:
                    guild = self.bot.get_guild(int(session["guild_id"]))
                    member = guild.get_member(user_id)
                    voice = member.voice if member else None
                    if voice and voice.channel and voice.channel.id == int(session["channel_id"]):
                        if live is None or session["join_time"] > live["join_time"]:
                            live = session

                for session in mine:
                    if live is not None and session["id"] == live["id"]:
                        continue
                    await self._close_stale_session(session)

                if live is None:
                    continue

                session_dict = dict(live)
                elapsed = await self._flush_voice_bucket(session_dict, now)
                if elapsed > 0:
                    await self.bot.db.execute(
                        """UPDATE statistics.voice_sessions SET last_flushed_at = $1 WHERE id = $2""",
                        now,
                        live["id"],
                    )
            except Exception:
                pass

    @Cog.listener()
    async def on_member_join(
        self,
        member: Member,
    ):
        if member.bot:
            return

        guild_id = member.guild.id
        user_id = member.id

        await self.bot.db.execute(
            """INSERT INTO statistics.joins (guild_id, user_id, date) VALUES ($1, $2, CURRENT_DATE)
            ON CONFLICT (guild_id, user_id, date) DO NOTHING""",
            guild_id,
            user_id,
        )

        await self.bot.db.execute(
            """INSERT INTO statistics.daily_joins (guild_id, date, joins)
            VALUES ($1, CURRENT_DATE, 1)
            ON CONFLICT (guild_id, date) DO UPDATE
            SET joins = statistics.daily_joins.joins + 1""",
            guild_id,
        )

        await self.bot.db.execute(
            """INSERT INTO statistics.hourly (guild_id, date, hour, joins) VALUES ($1, CURRENT_DATE, EXTRACT(HOUR FROM NOW() AT TIME ZONE 'UTC')::SMALLINT, 1)
            ON CONFLICT (guild_id, date, hour) DO UPDATE SET joins = statistics.hourly.joins + 1""",
            guild_id,
        )

    @Cog.listener()
    async def on_reaction_add(
        self,
        reaction: Reaction,
        user: Member,
    ):
        if user.bot or not reaction.message.guild:
            return

        guild_id = reaction.message.guild.id
        channel_id = reaction.message.channel.id

        channel_name = getattr(reaction.message.channel, "name", None)
        if channel_name:
            await self.bot.db.execute(
                """INSERT INTO channels (channel_id, guild_id, name) VALUES ($1, $2, $3)
                ON CONFLICT (channel_id) DO UPDATE SET name = $3, updated_at = NOW()""",
                channel_id,
                guild_id,
                channel_name,
            )

        await self.bot.db.execute(
            """INSERT INTO statistics.daily_channels (guild_id, channel_id, date, reactions_sent)
            VALUES ($1, $2, CURRENT_DATE, 1)
            ON CONFLICT (guild_id, channel_id, date) DO UPDATE
            SET reactions_sent = statistics.daily_channels.reactions_sent + 1""",
            guild_id,
            channel_id,
        )

        await self.bot.db.execute(
            """INSERT INTO statistics.daily (guild_id, date, reactions_sent)
            VALUES ($1, CURRENT_DATE, 1)
            ON CONFLICT (guild_id, date) DO UPDATE
            SET reactions_sent = statistics.daily.reactions_sent + 1""",
            guild_id,
        )

    @Cog.listener()
    async def on_member_remove(
        self,
        member: Member,
    ):
        if member.bot:
            return

        guild_id = member.guild.id

        await self.bot.db.execute(
            """INSERT INTO statistics.daily_leaves (guild_id, date, leaves)
            VALUES ($1, CURRENT_DATE, 1)
            ON CONFLICT (guild_id, date) DO UPDATE
            SET leaves = statistics.daily_leaves.leaves + 1""",
            guild_id,
        )

        await self.bot.db.execute(
            """INSERT INTO statistics.hourly (guild_id, date, hour, leaves) VALUES ($1, CURRENT_DATE, EXTRACT(HOUR FROM NOW() AT TIME ZONE 'UTC')::SMALLINT, 1)
            ON CONFLICT (guild_id, date, hour) DO UPDATE SET leaves = statistics.hourly.leaves + 1""",
            guild_id,
        )
