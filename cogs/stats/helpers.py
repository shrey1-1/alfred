# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
import decimal
import discord
from datetime import datetime, timedelta, timezone


class HelpersMixin:
    @staticmethod
    def _period_bounds():
        now = datetime.now(timezone.utc)
        today_date = now.date()
        today_start = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
        week_start = today_start - timedelta(days=today_start.weekday())
        month_start = today_start.replace(day=1)
        return today_date, today_start, week_start, month_start

    async def _fetch_message_overview(
        self,
        guild_id: int,
        user_id: int,
    ) -> dict:
        today_date, _, week_start, month_start = self._period_bounds()
        row = await self.bot.db.fetchrow(
            """SELECT
                COALESCE(SUM(messages_sent), 0) AS all_time,
                COALESCE(SUM(messages_sent) FILTER (WHERE date >= $3), 0) AS monthly,
                COALESCE(SUM(messages_sent) FILTER (WHERE date >= $4), 0) AS weekly,
                COALESCE(SUM(messages_sent) FILTER (WHERE date = $2), 0) AS today,
                COALESCE(SUM(messages_text), 0) AS text,
                COALESCE(SUM(messages_sticker), 0) AS sticker,
                COALESCE(SUM(messages_gif), 0) AS gif,
                COALESCE(SUM(messages_emoji), 0) AS emoji
            FROM statistics.member_activity
            WHERE guild_id = $1 AND user_id = $5""",
            guild_id,
            today_date,
            month_start.date(),
            week_start.date(),
            user_id,
        )
        return {k: int(v) for k, v in dict(row).items()}

    async def _fetch_top_message_channels(
        self,
        guild_id: int,
        user_id: int,
        limit: int = 3,
    ) -> list:
        return await self.bot.db.fetch(
            """SELECT channel_id, SUM(messages_sent) AS total
            FROM statistics.member_channel_activity
            WHERE guild_id = $1 AND user_id = $2
            GROUP BY channel_id ORDER BY total DESC LIMIT $3""",
            guild_id,
            user_id,
            limit,
        )

    async def _fetch_channel_message_overview(
        self,
        guild_id: int,
        user_id: int,
        channel_id: int,
    ) -> dict:
        today_date, _, week_start, month_start = self._period_bounds()
        row = await self.bot.db.fetchrow(
            """SELECT
                COALESCE(SUM(messages_sent), 0) AS all_time,
                COALESCE(SUM(messages_sent) FILTER (WHERE date >= $4), 0) AS monthly,
                COALESCE(SUM(messages_sent) FILTER (WHERE date >= $5), 0) AS weekly,
                COALESCE(SUM(messages_sent) FILTER (WHERE date = $3), 0) AS today
            FROM statistics.member_channel_activity
            WHERE guild_id = $1 AND channel_id = $2 AND user_id = $6""",
            guild_id,
            channel_id,
            today_date,
            month_start.date(),
            week_start.date(),
            user_id,
        )
        return {k: int(v) for k, v in dict(row).items()}

    async def _fetch_message_type_overview(
        self,
        guild_id: int,
        user_id: int,
        type_col: str,
    ) -> dict:
        today_date, _, week_start, month_start = self._period_bounds()
        row = await self.bot.db.fetchrow(
            f"""SELECT
                COALESCE(SUM({type_col}), 0) AS all_time,
                COALESCE(SUM({type_col}) FILTER (WHERE date >= $3), 0) AS monthly,
                COALESCE(SUM({type_col}) FILTER (WHERE date >= $4), 0) AS weekly,
                COALESCE(SUM({type_col}) FILTER (WHERE date = $2), 0) AS today
            FROM statistics.member_activity
            WHERE guild_id = $1 AND user_id = $5""",
            guild_id,
            today_date,
            month_start.date(),
            week_start.date(),
            user_id,
        )
        return {k: int(v) for k, v in dict(row).items()}

    async def _fetch_voice_overview(
        self,
        guild_id: int,
        user_id: int,
    ) -> dict:
        today_date, _, week_start, month_start = self._period_bounds()
        row = await self.bot.db.fetchrow(
            """SELECT
                COALESCE(SUM(voice_seconds), 0) AS all_time,
                COALESCE(SUM(voice_seconds) FILTER (WHERE date >= $3), 0) AS monthly,
                COALESCE(SUM(voice_seconds) FILTER (WHERE date >= $4), 0) AS weekly,
                COALESCE(SUM(voice_seconds) FILTER (WHERE date = $2), 0) AS today,
                COALESCE(SUM(voice_muted_seconds), 0) AS muted,
                COALESCE(SUM(voice_muted_seconds) FILTER (WHERE date >= $4), 0) AS muted_weekly,
                COALESCE(SUM(voice_muted_seconds) FILTER (WHERE date = $2), 0) AS muted_today,
                COALESCE(SUM(voice_deafened_seconds), 0) AS deafened,
                COALESCE(SUM(voice_deafened_seconds) FILTER (WHERE date >= $4), 0) AS deafened_weekly,
                COALESCE(SUM(voice_deafened_seconds) FILTER (WHERE date = $2), 0) AS deafened_today,
                COALESCE(SUM(voice_afk_seconds), 0) AS afk,
                COALESCE(SUM(voice_afk_seconds) FILTER (WHERE date >= $4), 0) AS afk_weekly,
                COALESCE(SUM(voice_afk_seconds) FILTER (WHERE date = $2), 0) AS afk_today,
                COALESCE(SUM(voice_locked_seconds), 0) AS locked,
                COALESCE(SUM(voice_unlocked_seconds), 0) AS unlocked
            FROM statistics.member_activity
            WHERE guild_id = $1 AND user_id = $5""",
            guild_id,
            today_date,
            month_start.date(),
            week_start.date(),
            user_id,
        )
        data = {k: int(v) for k, v in dict(row).items()}

        live = await self.bot.db.fetchrow(
            """SELECT is_locked,
                      GREATEST(0, EXTRACT(EPOCH FROM (
                          NOW() - COALESCE(last_flushed_at, join_time)))::INT) AS elapsed
            FROM statistics.voice_sessions
            WHERE guild_id = $1 AND user_id = $2 AND leave_time IS NULL
            ORDER BY join_time DESC LIMIT 1""",
            guild_id,
            user_id,
        )
        if live and live["elapsed"]:
            elapsed = int(live["elapsed"])
            for key in ("all_time", "monthly", "weekly", "today"):
                data[key] += elapsed
            data["locked" if live["is_locked"] else "unlocked"] += elapsed

        return data

    async def _fetch_top_voice_channels(
        self,
        guild_id: int,
        user_id: int,
        limit: int = 3,
    ) -> list:
        return await self.bot.db.fetch(
            """SELECT channel_id, SUM(
                   COALESCE(duration_seconds, GREATEST(0, EXTRACT(EPOCH FROM (NOW() AT TIME ZONE 'UTC' - join_time))::INT))
               ) AS total
            FROM statistics.voice_sessions
            WHERE guild_id = $1 AND user_id = $2
            GROUP BY channel_id ORDER BY total DESC LIMIT $3""",
            guild_id,
            user_id,
            limit,
        )

    async def _fetch_channel_voice_overview(
        self,
        guild_id: int,
        user_id: int,
        channel_id: int,
    ) -> dict:
        _, today_start, week_start, month_start = self._period_bounds()
        row = await self.bot.db.fetchrow(
            """SELECT
                COALESCE(SUM(COALESCE(duration_seconds, GREATEST(0, EXTRACT(EPOCH FROM (NOW() AT TIME ZONE 'UTC' - join_time))::INT))), 0) AS all_time,
                COALESCE(SUM(COALESCE(duration_seconds, GREATEST(0, EXTRACT(EPOCH FROM (NOW() AT TIME ZONE 'UTC' - join_time))::INT))) FILTER (WHERE join_time >= $4), 0) AS monthly,
                COALESCE(SUM(COALESCE(duration_seconds, GREATEST(0, EXTRACT(EPOCH FROM (NOW() AT TIME ZONE 'UTC' - join_time))::INT))) FILTER (WHERE join_time >= $5), 0) AS weekly,
                COALESCE(SUM(COALESCE(duration_seconds, GREATEST(0, EXTRACT(EPOCH FROM (NOW() AT TIME ZONE 'UTC' - join_time))::INT))) FILTER (WHERE join_time >= $6), 0) AS today
            FROM statistics.voice_sessions
            WHERE guild_id = $1 AND channel_id = $2 AND user_id = $3""",
            guild_id,
            channel_id,
            user_id,
            month_start,
            week_start,
            today_start,
        )
        return {k: int(v) for k, v in dict(row).items()}

    async def _fetch_channel_stats(
        self,
        guild_id: int,
        channel_id: int,
        lookback_days: int,
    ):
        if lookback_days == 1:
            today_dt = datetime.now(timezone.utc)
            daily_msgs = await self.bot.db.fetch(
                """
                SELECT LPAD(hour::text, 2, '0') || ':00' AS date,
                       COALESCE(SUM(messages_sent), 0) AS messages
                FROM statistics.hourly_channels
                WHERE guild_id = $1 AND channel_id = $2 AND date = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date
                GROUP BY hour
                ORDER BY hour
                """,
                guild_id,
                channel_id,
            )
            hours = [f"{str(h).zfill(2)}:00" for h in range(24)]
            msgs_by = {r["date"]: int(r["messages"]) for r in daily_msgs}
            data = [
                {
                    "date": datetime(
                        today_dt.year, today_dt.month, today_dt.day, h_idx, 0, tzinfo=timezone.utc
                    ),
                    "messages": msgs_by.get(h, 0),
                    "contributors": 0,
                }
                for h_idx, h in enumerate(hours)
            ]
        else:
            daily_msgs = await self.bot.db.fetch(
                f"""
                SELECT d.date::text AS date,
                       COALESCE(c.messages_sent, 0) AS messages
                FROM (SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - i AS date
                      FROM generate_series({lookback_days - 1}, 0, -1) i) d
                LEFT JOIN statistics.daily_channels c
                    ON c.date = d.date AND c.guild_id = $1 AND c.channel_id = $2
                ORDER BY d.date
                """,
                guild_id,
                channel_id,
            )
            daily_contribs = await self.bot.db.fetch(
                f"""
                SELECT d.date::text AS date,
                       COALESCE(COUNT(DISTINCT a.user_id), 0) AS contributors
                FROM (SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - i AS date
                      FROM generate_series({lookback_days - 1}, 0, -1) i) d
                LEFT JOIN statistics.member_channel_activity a
                    ON a.date = d.date AND a.guild_id = $1 AND a.channel_id = $2
                GROUP BY d.date
                ORDER BY d.date
                """,
                guild_id,
                channel_id,
            )
            msgs_by = {r["date"]: int(r["messages"]) for r in daily_msgs}
            cntr_by = {r["date"]: int(r["contributors"]) for r in daily_contribs}
            data = [
                {
                    "date": __import__("datetime").datetime.strptime(d, "%Y-%m-%d").date(),
                    "messages": msgs_by.get(d, 0),
                    "contributors": cntr_by.get(d, 0),
                }
                for d in sorted(msgs_by)
            ]

        total_msgs = sum(d["messages"] for d in data)
        total_contribs = await self.bot.db.fetchval(
            f"""SELECT COUNT(DISTINCT user_id) FROM statistics.member_channel_activity
            WHERE guild_id = $1 AND channel_id = $2
            AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - {lookback_days}""",
            guild_id,
            channel_id,
        )
        return data, total_msgs, int(total_contribs or 0)

    async def _fetch_server_messages_stats(
        self,
        guild_id: int,
        lookback_days: int,
    ):
        stats = await self.bot.db.fetchrow(
            f"""
            SELECT
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 1  THEN messages_sent ELSE 0 END), 0) AS messages_1d,
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 7  THEN messages_sent ELSE 0 END), 0) AS messages_7d,
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 30 THEN messages_sent ELSE 0 END), 0) AS messages_30d,
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 1  THEN voice_seconds ELSE 0 END) / 3600.0, 0) AS voice_1d,
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 7  THEN voice_seconds ELSE 0 END) / 3600.0, 0) AS voice_7d,
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 30 THEN voice_seconds ELSE 0 END) / 3600.0, 0) AS voice_30d,
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - {lookback_days} THEN messages_sent ELSE 0 END), 0) AS total_messages
            FROM statistics.daily
            WHERE guild_id = $1
            """,
            guild_id,
        )
        top_members = await self.bot.db.fetch(
            f"""
            SELECT COALESCE(mem.global_name, 'Unknown') AS username, SUM(m.messages_sent) AS total
            FROM statistics.member_activity m
            LEFT JOIN public.members mem ON m.user_id = mem.user_id
            WHERE m.guild_id = $1 AND m.date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - {lookback_days}
            GROUP BY mem.global_name ORDER BY total DESC LIMIT 3
            """,
            guild_id,
        )
        top_channels = await self.bot.db.fetch(
            f"""
            SELECT COALESCE(ch.name, 'unknown') AS name, SUM(c.messages_sent) AS total
            FROM statistics.daily_channels c
            LEFT JOIN public.channels ch ON c.channel_id = ch.channel_id
            WHERE c.guild_id = $1 AND c.date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - {lookback_days}
            GROUP BY ch.name ORDER BY total DESC LIMIT 3
            """,
            guild_id,
        )
        return (
            {
                "messages_1d": int(stats["messages_1d"]),
                "messages_7d": int(stats["messages_7d"]),
                "messages_30d": int(stats["messages_30d"]),
                "voice_1d": float(stats["voice_1d"]),
                "voice_7d": float(stats["voice_7d"]),
                "voice_30d": float(stats["voice_30d"]),
                "total_messages": int(stats["total_messages"]),
            },
            [dict(r) for r in top_members],
            [dict(r) for r in top_channels],
        )

    async def _fetch_voice_chart_data(
        self,
        guild_id: int,
        lookback_days: int,
    ):
        if lookback_days == 1:
            today_dt = datetime.now(timezone.utc)
            rows = await self.bot.db.fetch(
                """
                SELECT LPAD(hour::text, 2, '0') || ':00' AS date,
                       COALESCE(SUM(voice_seconds), 0) / 3600.0 AS voice_hours
                FROM statistics.hourly
                WHERE guild_id = $1 AND date = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date
                GROUP BY hour
                ORDER BY hour
                """,
                guild_id,
            )
            hours = [f"{str(h).zfill(2)}:00" for h in range(24)]
            voice_by = {r["date"]: float(r["voice_hours"] or 0) for r in rows}
            dates = [
                datetime(today_dt.year, today_dt.month, today_dt.day, h_idx, 0, tzinfo=timezone.utc)
                for h_idx in range(24)
            ]
            voice_hours = [voice_by.get(h, 0.0) for h in hours]
            contributors = [0 for _ in hours]
        else:
            rows = await self.bot.db.fetch(
                f"""
                SELECT d.date,
                       COALESCE(s.voice_seconds, 0) / 3600.0 AS voice_hours,
                       COUNT(DISTINCT a.user_id) AS contributors
                FROM (SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - i AS date FROM generate_series({lookback_days - 1}, 0, -1) i) d
                LEFT JOIN statistics.daily s ON s.date = d.date AND s.guild_id = $1
                LEFT JOIN statistics.member_activity a
                    ON a.date = d.date AND a.guild_id = $1 AND a.voice_seconds > 0
                GROUP BY d.date, s.voice_seconds
                ORDER BY d.date
                """,
                guild_id,
            )
            dates = [r["date"] for r in rows]
            voice_hours = [float(r["voice_hours"] or 0) for r in rows]
            contributors = [int(r["contributors"] or 0) for r in rows]

        total_contributors = await self.bot.db.fetchval(
            f"""SELECT COUNT(DISTINCT user_id) FROM statistics.member_activity
            WHERE guild_id = $1 AND voice_seconds > 0
            AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - {lookback_days}""",
            guild_id,
        )
        return {
            "dates": dates,
            "voice_hours": voice_hours,
            "contributors": contributors,
            "total_hours": sum(voice_hours),
            "total_contributors": int(total_contributors or 0),
        }

    async def _fetch_status_chart_data(
        self,
        guild_id: int,
        lookback_days: int,
    ):
        if lookback_days == 1:
            today_dt = datetime.now(timezone.utc)
            rows = await self.bot.db.fetch(
                """
                SELECT
                    LPAD(EXTRACT(HOUR FROM snapshot_time AT TIME ZONE 'UTC')::text, 2, '0') || ':00' AS date,
                    ROUND(AVG(online_count))::int  AS online,
                    ROUND(AVG(dnd_count))::int     AS dnd,
                    ROUND(AVG(idle_count))::int    AS idle
                FROM statistics.status_snapshots
                WHERE guild_id = $1 AND snapshot_time >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date
                GROUP BY EXTRACT(HOUR FROM snapshot_time AT TIME ZONE 'UTC')
                ORDER BY EXTRACT(HOUR FROM snapshot_time AT TIME ZONE 'UTC')
                """,
                guild_id,
            )
            hours = [f"{str(h).zfill(2)}:00" for h in range(24)]
            data_by = {
                r["date"]: {"online": r["online"], "dnd": r["dnd"], "idle": r["idle"]} for r in rows
            }
            return [
                {
                    "date": datetime(
                        today_dt.year, today_dt.month, today_dt.day, h_idx, 0, tzinfo=timezone.utc
                    ),
                    "online": data_by.get(h, {}).get("online", 0),
                    "dnd": data_by.get(h, {}).get("dnd", 0),
                    "idle": data_by.get(h, {}).get("idle", 0),
                }
                for h_idx, h in enumerate(hours)
            ]
        else:
            rows = await self.bot.db.fetch(
                f"""
                SELECT
                    date_trunc('day', snapshot_time AT TIME ZONE 'UTC')::date AS date,
                    ROUND(AVG(online_count))::int  AS online,
                    ROUND(AVG(dnd_count))::int     AS dnd,
                    ROUND(AVG(idle_count))::int    AS idle
                FROM statistics.status_snapshots
                WHERE guild_id = $1 AND snapshot_time >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - {lookback_days}
                GROUP BY date_trunc('day', snapshot_time AT TIME ZONE 'UTC')::date
                ORDER BY date
                """,
                guild_id,
            )
            return [
                {"date": r["date"], "online": r["online"], "dnd": r["dnd"], "idle": r["idle"]}
                for r in rows
            ]

    async def _fetch_server_overview_stats(
        self,
        guild_id: int,
    ):
        stats = await self.bot.db.fetchrow(
            """
            SELECT
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 1  THEN messages_sent ELSE 0 END), 0) AS messages_1d,
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 7  THEN messages_sent ELSE 0 END), 0) AS messages_7d,
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 14 THEN messages_sent ELSE 0 END), 0) AS messages_14d,
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 1  THEN voice_seconds ELSE 0 END) / 3600.0, 0) AS voice_1d,
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 7  THEN voice_seconds ELSE 0 END) / 3600.0, 0) AS voice_7d,
                COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 14 THEN voice_seconds ELSE 0 END) / 3600.0, 0) AS voice_14d,
                (SELECT array_agg(COALESCE(messages_sent, 0) ORDER BY d.date)
                 FROM (SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - i AS date FROM generate_series(6, 0, -1) i) d
                 LEFT JOIN statistics.daily s ON s.date = d.date AND s.guild_id = $1) AS messages_7d_series,
                (SELECT array_agg(COALESCE(voice_seconds, 0) ORDER BY d.date)
                 FROM (SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - i AS date FROM generate_series(6, 0, -1) i) d
                 LEFT JOIN statistics.daily s ON s.date = d.date AND s.guild_id = $1) AS voice_7d_seconds_series
            FROM statistics.daily
            WHERE guild_id = $1
            """,
            guild_id,
        )
        contribs = await self.bot.db.fetchrow(
            """
            SELECT
                COUNT(DISTINCT CASE WHEN ma.date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '1 day'  THEN ma.user_id END) AS c_1d,
                COUNT(DISTINCT CASE WHEN ma.date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '7 days' THEN ma.user_id END) AS c_7d,
                COUNT(DISTINCT CASE WHEN ma.date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '14 days' THEN ma.user_id END) AS c_14d
            FROM statistics.member_activity ma
            WHERE ma.guild_id = $1 AND ma.messages_sent > 0
            """,
            guild_id,
        )
        return stats, contribs

    def _is_ignored(
        self,
        guild_id: int,
        channel,
    ) -> bool:
        ignored = self._ignored_channels.get(guild_id)
        if not ignored:
            return False
        cid = getattr(channel, "id", None)
        if cid in ignored:
            return True
        parent_id = getattr(channel, "parent_id", None)
        return parent_id in ignored

    def _safe_convert_to_float(
        self,
        value,
    ):
        if isinstance(value, (int, float)):
            return float(value)
        elif isinstance(value, decimal.Decimal):
            return float(value)
        return 0.0

    def _is_ignored_member(self, member) -> bool:
        guild = getattr(member, "guild", None)
        if guild is None:
            return False

        guild_id = guild.id
        if member.id in self._ignored_users.get(guild_id, set()):
            return True
        ignored_roles = self._ignored_roles.get(guild_id, set())
        return any(role.id in ignored_roles for role in getattr(member, "roles", ()))

    async def _fetch_top_stats(
        self,
        guild_id: int,
    ):
        top_members = await self.bot.db.fetch(
            """SELECT COALESCE(mem.global_name,'Unknown') AS username, SUM(m.messages_sent) AS total
            FROM statistics.member_activity m LEFT JOIN public.members mem ON m.user_id=mem.user_id
            WHERE m.guild_id=$1 GROUP BY mem.global_name ORDER BY total DESC LIMIT 3""",
            guild_id,
        )
        top_channels = await self.bot.db.fetch(
            """SELECT COALESCE(ch.name,'unknown') AS name, SUM(c.messages_sent) AS total
            FROM statistics.daily_channels c LEFT JOIN public.channels ch ON c.channel_id=ch.channel_id
            WHERE c.guild_id=$1 GROUP BY ch.name ORDER BY total DESC LIMIT 3""",
            guild_id,
        )
        top_vm = await self.bot.db.fetch(
            """SELECT COALESCE(mem.global_name,'Unknown') AS username, SUM(m.voice_seconds) AS total_secs
            FROM statistics.member_activity m LEFT JOIN public.members mem ON m.user_id=mem.user_id
            WHERE m.guild_id=$1 AND m.voice_seconds > 0
            GROUP BY mem.global_name ORDER BY total_secs DESC LIMIT 1""",
            guild_id,
        )
        top_vc = await self.bot.db.fetch(
            """SELECT COALESCE(ch.name,'unknown') AS name, SUM(vs.duration_seconds) AS total_secs
            FROM statistics.voice_sessions vs
            LEFT JOIN public.channels ch ON vs.channel_id=ch.channel_id
            WHERE vs.guild_id=$1 AND vs.duration_seconds IS NOT NULL AND vs.duration_seconds > 0
            GROUP BY ch.name ORDER BY total_secs DESC LIMIT 1""",
            guild_id,
        )
        return top_members, top_channels, top_vm, top_vc

    def _build_top_stats(
        self,
        top_members,
        top_channels,
        top_vm,
        top_vc,
    ):
        return {
            "members": [{"username": m["username"], "total": m["total"]} for m in top_members],
            "channels": [{"name": c["name"], "total": c["total"]} for c in top_channels],
            "voice_members": [
                {"username": m["username"], "total_secs": int(m["total_secs"] or 0)} for m in top_vm
            ],
            "voice_channels": [
                {"name": c["name"], "total_secs": int(c["total_secs"] or 0)} for c in top_vc
            ],
        }

    async def _fetch_members_chart_data(
        self,
        guild_id: int,
        lookback_days: int,
    ):
        if lookback_days == 1:
            today_dt = datetime.now(timezone.utc)
            rows = await self.bot.db.fetch(
                """
                SELECT LPAD(hour::text, 2, '0') || ':00' AS date,
                       COALESCE(SUM(joins), 0) AS joins,
                       COALESCE(SUM(leaves), 0) AS leaves
                FROM statistics.hourly
                WHERE guild_id = $1 AND date = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date
                GROUP BY hour
                ORDER BY hour
                """,
                guild_id,
            )
            hours = [f"{str(h).zfill(2)}:00" for h in range(24)]
            data_by = {r["date"]: {"joins": r["joins"], "leaves": r["leaves"]} for r in rows}
            dates = [
                datetime(today_dt.year, today_dt.month, today_dt.day, h_idx, 0, tzinfo=timezone.utc)
                for h_idx in range(24)
            ]
            joins_data = [data_by.get(h, {}).get("joins", 0) for h in hours]
            leaves_data = [data_by.get(h, {}).get("leaves", 0) for h in hours]
        else:
            joins = await self.bot.db.fetch(
                f"""
                SELECT d.date, COALESCE(j.joins, 0) AS joins
                FROM (SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - i AS date FROM generate_series({lookback_days - 1}, 0, -1) i) d
                LEFT JOIN statistics.daily_joins j ON j.date = d.date AND j.guild_id = $1
                ORDER BY d.date
                """,
                guild_id,
            )

            leaves = await self.bot.db.fetch(
                f"""
                SELECT d.date, COALESCE(l.leaves, 0) AS leaves
                FROM (SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - i AS date FROM generate_series({lookback_days - 1}, 0, -1) i) d
                LEFT JOIN statistics.daily_leaves l ON l.date = d.date AND l.guild_id = $1
                ORDER BY d.date
                """,
                guild_id,
            )

            dates = [r["date"] for r in joins]
            joins_data = [int(r["joins"]) for r in joins]
            leaves_data = [int(r["leaves"]) for r in leaves]

        return {"dates": dates, "joins": joins_data, "leaves": leaves_data}
