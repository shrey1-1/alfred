"""Everything the /user dashboard shows, read from the stats and leveling tables.

Dates are UTC, like the stats listeners that write them. A day before tracking began
is "no data" (None), never zero: `stats_since` is the server's first tracked day, and
`hourly_since` / `xp_since` are when migration 021 started the newer tables.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from cogs.setup.leveling.leveling import required_xp

PERIODS = {
    "today": "Today",
    "7d": "Last 7 days",
    "30d": "Last 30 days",
    "90d": "Last 90 days",
    "year": "This year",
    "all": "All time",
}
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def today() -> date:
    return datetime.now(UTC).date()


def period_start(period: str, now: date) -> date | None:
    """First day of the period (inclusive); None means all time."""
    days = {"today": 0, "7d": 6, "30d": 29, "90d": 89}
    if period in days:
        return now - timedelta(days=days[period])
    if period == "year":
        return now.replace(month=1, day=1)
    return None


def streaks(active: set[date], now: date) -> tuple[int, int]:
    """(current, longest) runs of consecutive active days. The current streak survives
    an inactive today (the day isn't over), so it counts back from yesterday then."""
    longest = run = 0
    prev = None
    for d in sorted(active):
        run = run + 1 if prev and d - prev == timedelta(days=1) else 1
        longest = max(longest, run)
        prev = d
    day = now if now in active else now - timedelta(days=1)
    current = 0
    while day in active:
        current += 1
        day -= timedelta(days=1)
    return current, longest


def busiest_weekday(per_day: dict[date, int]) -> str | None:
    totals = [0] * 7
    for d, n in per_day.items():
        totals[d.weekday()] += n
    return WEEKDAYS[totals.index(max(totals))] if any(totals) else None


def level_progress(xp: int, level: int, formula: float) -> tuple[int, int, float]:
    """(xp into this level, xp this level needs, fraction done), as leveling.py counts it."""
    need = required_xp(level + 1, formula)
    return xp, need, min(1.0, xp / need) if need else 0.0


def messages_to_level(remaining_xp: int, cfg: dict | None) -> int | None:
    """Messages still needed at the server's average XP per message (one award per
    cooldown, so this is also a floor on minutes). None when leveling is off."""
    if not cfg or not cfg.get("status"):
        return None
    per_msg = (cfg["xp_min"] + cfg["xp_max"]) / 2 * float(cfg["xp_multiplier"])
    return max(0, -(-remaining_xp // max(1, int(per_msg))))  # ceiling division


@dataclass(frozen=True)
class Achievement:
    key: str
    name: str
    detail: str
    metric: str  # messages | voice_hours | streak | level | member_days
    goal: int


ACHIEVEMENTS = [
    Achievement("msg100", "First words", "Send 100 messages", "messages", 100),
    Achievement("msg1k", "Regular", "Send 1,000 messages", "messages", 1_000),
    Achievement("msg10k", "Chatterbox", "Send 10,000 messages", "messages", 10_000),
    Achievement("msg50k", "Legend of the chat", "Send 50,000 messages", "messages", 50_000),
    Achievement("vc10", "On air", "Spend 10 hours in voice", "voice_hours", 10),
    Achievement("vc100", "Night owl", "Spend 100 hours in voice", "voice_hours", 100),
    Achievement("vc500", "Lives in voice", "Spend 500 hours in voice", "voice_hours", 500),
    Achievement("st7", "Week streak", "Be active 7 days in a row", "streak", 7),
    Achievement("st30", "Month streak", "Be active 30 days in a row", "streak", 30),
    Achievement("st100", "Unstoppable", "Be active 100 days in a row", "streak", 100),
    Achievement("lv10", "Level 10", "Reach level 10", "level", 10),
    Achievement("lv25", "Level 25", "Reach level 25", "level", 25),
    Achievement("lv50", "Level 50", "Reach level 50", "level", 50),
    Achievement("old1", "One year in", "Be a member for a year", "member_days", 365),
    Achievement("old3", "Veteran", "Be a member for three years", "member_days", 1095),
]


def badge_label(a: Achievement) -> str:
    """What the badge shows: its goal, short (1k, 100h, 30d, Lv25, 3y)."""
    if a.metric == "messages":
        return f"{a.goal // 1000}k" if a.goal >= 1000 else str(a.goal)
    return {
        "voice_hours": f"{a.goal}h",
        "streak": f"{a.goal}d",
        "level": f"Lv{a.goal}",
        "member_days": f"{a.goal // 365}y",
    }[a.metric]


RARE = 0.05  # held by under 5% of the server's tracked members


def achievements(values: dict[str, float], holders: dict[str, int], members: int) -> list[dict]:
    """Each achievement with progress and rarity. `values` holds the member's metrics
    (streak is the longest one); `holders` counts members who have each, where known."""
    out = []
    for a in ACHIEVEMENTS:
        have = values.get(a.metric, 0) or 0
        share = holders[a.key] / members if a.key in holders and members else None
        out.append(
            {
                "key": a.key,
                "name": a.name,
                "detail": a.detail,
                "label": badge_label(a),
                "earned": have >= a.goal,
                "progress": min(1.0, have / a.goal),
                "share": share,
                "rare": share is not None and share < RARE,
            }
        )
    return out


def percent_above(rank: int | None, total: int) -> float | None:
    """Share of ranked members this one is ahead of."""
    if not rank or total < 2:
        return None
    return (total - rank) / (total - 1)


async def _rank(db, guild_id: int, user_id: int, start: date | None, end: date) -> dict:
    row = await db.fetchrow(
        """WITH t AS (
               SELECT user_id, SUM(messages_sent) AS m, SUM(voice_seconds) AS v
               FROM statistics.member_activity
               WHERE guild_id = $1 AND ($3::date IS NULL OR date >= $3) AND date <= $4
               GROUP BY user_id
           ), r AS (
               SELECT user_id, m, v,
                      CASE WHEN m > 0 THEN RANK() OVER (ORDER BY m DESC) END AS text_rank,
                      CASE WHEN v > 0 THEN RANK() OVER (ORDER BY v DESC) END AS voice_rank,
                      COUNT(*) FILTER (WHERE m > 0) OVER () AS text_total,
                      COUNT(*) FILTER (WHERE v > 0) OVER () AS voice_total
               FROM t
           )
           SELECT text_rank, voice_rank, text_total, voice_total FROM r WHERE user_id = $2""",
        guild_id,
        user_id,
        start,
        end,
    )
    return dict(row) if row else {"text_rank": None, "voice_rank": None}


async def load(db, guild_id: int, user_id: int, period: str, member_days: int) -> dict:
    """The raw numbers for one member and period. Channel ids come back unfiltered:
    the cog drops channels the viewer can't see."""
    now = today()
    start = period_start(period, now)

    opted_out = await db.fetchval(
        "SELECT EXISTS (SELECT 1 FROM statistics.guild_optout WHERE guild_id = $1)", guild_id
    )
    ignored = await db.fetchval(
        "SELECT EXISTS (SELECT 1 FROM statistics.ignored_users"
        " WHERE guild_id = $1 AND user_id = $2)",
        guild_id,
        user_id,
    )
    stats_since = await db.fetchval(
        "SELECT MIN(date) FROM statistics.daily WHERE guild_id = $1", guild_id
    )
    added = await db.fetchval("SELECT applied_at FROM schema_migrations WHERE name LIKE '021%'")
    new_since = added.astimezone(UTC).date() if added else now

    days = await db.fetch(
        """SELECT date, messages_sent, voice_seconds,
                  voice_afk_seconds, voice_muted_seconds, voice_deafened_seconds
           FROM statistics.member_activity
           WHERE guild_id = $1 AND user_id = $2 ORDER BY date""",
        guild_id,
        user_id,
    )
    channels = await db.fetch(
        """SELECT channel_id, SUM(messages_sent)::bigint AS n
           FROM statistics.member_channel_activity
           WHERE guild_id = $1 AND user_id = $2 AND ($3::date IS NULL OR date >= $3)
           GROUP BY channel_id ORDER BY n DESC""",
        guild_id,
        user_id,
        start,
    )
    voice = await db.fetch(
        """SELECT channel_id, COUNT(*) AS sessions,
                  SUM(secs)::bigint AS seconds, MAX(secs)::bigint AS longest
           FROM (
               SELECT channel_id,
                      COALESCE(duration_seconds,
                               EXTRACT(EPOCH FROM NOW() - join_time))::bigint AS secs
               FROM statistics.voice_sessions
               WHERE guild_id = $1 AND user_id = $2
                 AND ($3::date IS NULL OR join_time >= $3::date)
           ) s
           GROUP BY channel_id ORDER BY seconds DESC""",
        guild_id,
        user_id,
        start,
    )
    hourly = await db.fetch(
        """SELECT EXTRACT(ISODOW FROM date)::int - 1 AS dow, hour, SUM(messages_sent)::bigint AS n
           FROM statistics.member_hourly
           WHERE guild_id = $1 AND user_id = $2 AND ($3::date IS NULL OR date >= $3)
           GROUP BY 1, 2""",
        guild_id,
        user_id,
        start,
    )
    level = await db.fetchrow(
        "SELECT * FROM level.member WHERE guild_id = $1 AND user_id = $2", guild_id, user_id
    )
    cfg = await db.fetchrow(
        """SELECT status, xp_min, xp_max, xp_multiplier, formula_multiplier
           FROM level.config WHERE guild_id = $1""",
        guild_id,
    )
    xp_rank = await db.fetchrow(
        """SELECT (SELECT COUNT(*) FROM level.member
                   WHERE guild_id = $1 AND total_xp > COALESCE(m.total_xp, 0)) + 1 AS rank,
                  (SELECT COUNT(*) FROM level.member WHERE guild_id = $1 AND total_xp > 0) AS total
           FROM (SELECT total_xp FROM level.member WHERE guild_id = $1 AND user_id = $2) m""",
        guild_id,
        user_id,
    )
    next_role = await db.fetchrow(
        """SELECT role_id, level FROM level.role
           WHERE guild_id = $1 AND level > $2 ORDER BY level LIMIT 1""",
        guild_id,
        level["level"] if level else 0,
    )
    history = await db.fetch(
        """SELECT date, total_xp FROM level.history
           WHERE guild_id = $1 AND user_id = $2 AND ($3::date IS NULL OR date >= $3)
           ORDER BY date""",
        guild_id,
        user_id,
        start,
    )
    holders_row = await db.fetchrow(
        """SELECT COUNT(*) AS members,
                  COUNT(*) FILTER (WHERE m >= 100) AS msg100,
                  COUNT(*) FILTER (WHERE m >= 1000) AS msg1k,
                  COUNT(*) FILTER (WHERE m >= 10000) AS msg10k,
                  COUNT(*) FILTER (WHERE m >= 50000) AS msg50k,
                  COUNT(*) FILTER (WHERE v >= 36000) AS vc10,
                  COUNT(*) FILTER (WHERE v >= 360000) AS vc100,
                  COUNT(*) FILTER (WHERE v >= 1800000) AS vc500
           FROM (SELECT SUM(messages_sent) AS m, SUM(voice_seconds) AS v
                 FROM statistics.member_activity WHERE guild_id = $1 GROUP BY user_id) t""",
        guild_id,
    )
    level_holders = await db.fetchrow(
        """SELECT COUNT(*) FILTER (WHERE level >= 10) AS lv10,
                  COUNT(*) FILTER (WHERE level >= 25) AS lv25,
                  COUNT(*) FILTER (WHERE level >= 50) AS lv50
           FROM level.member WHERE guild_id = $1""",
        guild_id,
    )

    week, month = now - timedelta(days=6), now - timedelta(days=29)
    ranks = {
        "period": await _rank(db, guild_id, user_id, start, now),
        "week": await _rank(db, guild_id, user_id, week, now),
        "prev_week": await _rank(
            db, guild_id, user_id, week - timedelta(days=7), week - timedelta(days=1)
        ),
        "month": await _rank(db, guild_id, user_id, month, now),
        "prev_month": await _rank(
            db, guild_id, user_id, month - timedelta(days=30), month - timedelta(days=1)
        ),
    }
    holders = {k: v for k, v in dict(holders_row).items() if k != "members"}
    holders.update(dict(level_holders))

    return {
        "now": now,
        "period": period,
        "start": start,
        "opted_out": opted_out,
        "ignored": ignored,
        "stats_since": stats_since,
        "new_since": new_since,
        "days": [dict(r) for r in days],
        "channels": [dict(r) for r in channels],
        "voice": [dict(r) for r in voice],
        "hourly": [dict(r) for r in hourly],
        "level": dict(level) if level else None,
        "config": dict(cfg) if cfg else None,
        "xp_rank": dict(xp_rank) if xp_rank else None,
        "next_role": dict(next_role) if next_role else None,
        "history": [dict(r) for r in history],
        "ranks": ranks,
        "holders": holders,
        "tracked_members": holders_row["members"],
        "member_days": member_days,
    }


def summarize(raw: dict) -> dict:
    """Totals, streaks and achievements worked out from `load`'s rows."""
    now, start = raw["now"], raw["start"]
    msgs = {r["date"]: r["messages_sent"] for r in raw["days"]}
    voice = {r["date"]: r["voice_seconds"] for r in raw["days"]}
    active = {d for d in msgs if msgs[d] or voice.get(d)}
    in_period = [r for r in raw["days"] if start is None or r["date"] >= start]

    def total(series: dict, since: date | None) -> int:
        return sum(n for d, n in series.items() if since is None or d >= since)

    first = start or raw["stats_since"] or now
    if raw["stats_since"]:
        first = max(first, raw["stats_since"])
    span = (now - first).days + 1
    current, longest = streaks(active, now)
    sessions = sum(v["sessions"] for v in raw["voice"])
    voice_secs = sum(r["voice_seconds"] for r in in_period)
    afk = sum(r["voice_afk_seconds"] or 0 for r in in_period)
    lv = raw["level"] or {"xp": 0, "level": 0, "total_xp": 0}
    formula = float((raw["config"] or {}).get("formula_multiplier") or 1.0)
    into, need, frac = level_progress(lv["xp"], lv["level"], formula)

    values = {
        "messages": total(msgs, None),
        "voice_hours": total(voice, None) / 3600,
        "streak": longest,
        "level": lv["level"],
        "member_days": raw["member_days"],
    }
    return {
        "messages": {
            "lifetime": values["messages"],
            "today": msgs.get(now, 0),
            "week": total(msgs, now - timedelta(days=6)),
            "month": total(msgs, now - timedelta(days=29)),
            "period": total(msgs, start),
            "per_day": total(msgs, start) / span if span > 0 else 0,
            "weekday": busiest_weekday(
                {d: n for d, n in msgs.items() if start is None or d >= start}
            ),
        },
        "voice": {
            "lifetime": total(voice, None),
            "today": voice.get(now, 0),
            "week": total(voice, now - timedelta(days=6)),
            "month": total(voice, now - timedelta(days=29)),
            "period": voice_secs,
            "afk": afk,
            "muted": sum(r["voice_muted_seconds"] or 0 for r in in_period),
            "deafened": sum(r["voice_deafened_seconds"] or 0 for r in in_period),
            "sessions": sessions,
            "average": sum(v["seconds"] for v in raw["voice"]) / sessions if sessions else 0,
            "longest": max((v["longest"] for v in raw["voice"]), default=0),
        },
        "streak": {"current": current, "longest": longest},
        "level": {
            "level": lv["level"],
            "total_xp": lv["total_xp"],
            "into": into,
            "need": need,
            "fraction": frac,
            "messages_left": messages_to_level(need - into, raw["config"]),
        },
        "achievements": achievements(values, raw["holders"], raw["tracked_members"]),
        "series": {"messages": msgs, "voice": voice},
    }
