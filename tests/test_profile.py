"""/user dashboard: the date maths, drawing every tab, and the real queries."""

import os
from datetime import date, timedelta

import pytest
from PIL import Image

from bot import db
from cogs.profile import data, draw, parse_accent

NOW = date(2026, 12, 19)  # a Saturday


def test_periods():
    assert data.period_start("today", NOW) == NOW
    assert data.period_start("7d", NOW) == date(2026, 12, 13)
    assert data.period_start("year", NOW) == date(2026, 1, 1)
    assert data.period_start("all", NOW) is None


def test_streaks():
    run = {NOW - timedelta(days=i) for i in range(1, 4)}  # yesterday and the two before
    assert data.streaks(run, NOW) == (3, 3)  # an inactive today doesn't break it yet
    assert data.streaks(run | {NOW}, NOW) == (4, 4)
    gap = run | {NOW - timedelta(days=i) for i in range(10, 16)}
    assert data.streaks(gap, NOW) == (3, 6)
    assert data.streaks({NOW - timedelta(days=2)}, NOW) == (0, 1)
    assert data.streaks(set(), NOW) == (0, 0)


def test_busiest_weekday_and_level_maths():
    assert data.busiest_weekday({NOW: 5, NOW - timedelta(days=1): 9}) == "Fri"
    assert data.busiest_weekday({}) is None
    assert data.level_progress(0, 0, 1.0) == (0, 75, 0.0)  # level 1 needs 75 XP
    cfg = {"status": True, "xp_min": 15, "xp_max": 25, "xp_multiplier": 1.0}
    assert data.messages_to_level(75, cfg) == 4  # 20 a message, rounded up
    assert data.messages_to_level(75, {**cfg, "status": False}) is None


def test_achievements_progress_and_rarity():
    got = {
        a["key"]: a
        for a in data.achievements(
            {"messages": 1500, "voice_hours": 5, "streak": 7, "level": 3, "member_days": 10},
            {"msg1k": 1, "vc10": 40},
            100,
        )
    }
    assert got["msg1k"]["earned"] and got["msg1k"]["rare"]  # 1 of 100 members
    assert got["vc10"]["progress"] == 0.5 and not got["vc10"]["rare"]
    assert got["st7"]["earned"] and got["st7"]["share"] is None  # rarity unknown, not 0
    assert data.percent_above(1, 11) == 1.0 and data.percent_above(None, 5) is None


def test_accent_parsing():
    assert parse_accent("#5865F2") == 0x5865F2 and parse_accent("5865f2") == 0x5865F2
    assert parse_accent("auto") is None
    with pytest.raises(ValueError):
        parse_accent("blue")


def test_bars_mark_days_before_tracking_as_no_data():
    since = NOW - timedelta(days=2)
    vals, labels = draw.bucketed({NOW: 4}, NOW - timedelta(days=6), NOW, since)
    assert vals == [None, None, None, None, 0, 0, 4] and len(labels) == 7
    vals, _ = draw.bucketed({}, NOW - timedelta(days=89), NOW, None)
    assert len(vals) == 13 and set(vals) == {None}  # weekly buckets, nothing tracked
    vals, labels = draw.bucketed({NOW: 1}, date(2026, 1, 1), NOW, date(2026, 6, 1))
    assert len(vals) == 12 and vals[:5] == [None] * 5 and vals[-1] == 1


def _raw(full: bool) -> dict:
    days = [
        {
            "date": NOW - timedelta(days=i),
            "messages_sent": (i * 7) % 40 if full else 0,
            "voice_seconds": (i * 900) % 7200 if full else 0,
            "voice_afk_seconds": 60,
            "voice_muted_seconds": 120,
            "voice_deafened_seconds": 0,
        }
        for i in range(400 if full else 0)
    ]
    return {
        "now": NOW,
        "period": "30d",
        "start": NOW - timedelta(days=29),
        "opted_out": False,
        "ignored": False,
        "stats_since": NOW - timedelta(days=380) if full else NOW,
        "new_since": NOW - timedelta(days=20) if full else NOW,
        "days": days,
        "channels": [],
        "voice": [{"channel_id": 1, "sessions": 9, "seconds": 20000, "longest": 7000}]
        if full
        else [],
        "hourly": [{"dow": d, "hour": h, "n": d * h} for d in range(7) for h in range(24)]
        if full
        else [],
        "level": {"xp": 120, "level": 6, "total_xp": 4000} if full else None,
        "config": {"status": True, "xp_min": 15, "xp_max": 25, "xp_multiplier": 1.0},
        "xp_rank": {"rank": 3, "total": 40} if full else None,
        "next_role": None,
        "history": [
            {"date": NOW - timedelta(days=i), "total_xp": 4000 - i * 50} for i in range(20, -1, -1)
        ]
        if full
        else [],
        "ranks": {
            k: {"text_rank": 2, "voice_rank": 5, "text_total": 30, "voice_total": 12}
            if full
            else {"text_rank": None, "voice_rank": None}
            for k in ("period", "week", "prev_week", "month", "prev_month")
        },
        "holders": {"msg100": 4},
        "tracked_members": 40,
        "member_days": 500,
    }


def _info(full: bool) -> dict:
    return {
        "id": 1,
        "display_name": "Shrey 🎮 with a long display name" if full else "x",
        "username": "shrey",
        "avatar": Image.new("RGBA", (64, 64), (200, 60, 90, 255)) if full else None,
        "banner": Image.new("RGBA", (600, 240), (30, 90, 160, 255)) if full else None,
        "accent": None,
        "title": "Night owl" if full else None,
        "bio": "Here for the music and the memes." if full else None,
        "created": date(2020, 1, 1),
        "joined": date(2024, 1, 1),
        "member_for": "2y 11mo",
        "top_role": ("Moderator", (52, 152, 219)) if full else None,
        "updated": "19 Dec 2026, 12:00",
        "channels": [("#general", 300), ("#memes", 120), ("Other", 40)] if full else [],
        "voice_channels": [("Lounge", 18000), ("Gaming", 2000)] if full else [],
        "next_role": ("Regular", None, 10) if full else None,
    }


@pytest.mark.parametrize("full", [True, False])
@pytest.mark.parametrize("tab", list(draw.TABS))
def test_every_tab_draws(tab, full):
    raw = _raw(full)
    png = draw.dashboard(_info(full), raw, data.summarize(raw), tab)
    assert png.startswith(b"\x89PNG") and len(png) > 10_000


def test_compare_and_notice_draw():
    a, b = _info(True), _info(False)
    a["period_label"] = "Last 30 days"
    rows = [("Messages", 10, 0, draw.num), ("Voice time", 3600, 7200, draw.hours)]
    assert draw.compare(a, b, rows).startswith(b"\x89PNG")
    assert draw.notice(b, "No activity tracked", "Tracking is off.").startswith(b"\x89PNG")


DB_URL = os.environ.get("TEST_DATABASE_URL")
GUILD, USER = 900_000_000_000_000_101, 900_000_000_000_000_102


@pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set")
async def test_queries_run_against_the_schema():
    pool = await db.connect(DB_URL, 1, 2)
    try:
        await db.migrate(pool)
        await pool.execute(
            "INSERT INTO statistics.member_activity (guild_id, user_id, date, messages_sent)"
            " VALUES ($1, $2, CURRENT_DATE, 5) ON CONFLICT DO NOTHING",
            GUILD,
            USER,
        )
        for period in data.PERIODS:
            raw = await data.load(pool, GUILD, USER, period, 30)
            data.summarize(raw)
        assert raw["ranks"]["period"]["text_rank"] == 1
        assert raw["new_since"] is not None
    finally:
        await pool.execute("DELETE FROM statistics.member_activity WHERE guild_id = $1", GUILD)
        await pool.close()


def test_rank_change_wording():
    assert draw.delta(3, 5) == ("up 2 places", draw.GOOD)
    assert draw.delta(4, 3) == ("down 1 place", draw.BAD)
    assert draw.delta(None, 2)[0] == "not ranked" and draw.delta(2, None)[0] == "new this period"


def test_untracked_members_are_refused_everywhere():
    from cogs.profile import Profile

    assert Profile.untracked({"opted_out": False, "ignored": False}) is None
    assert "off" in Profile.untracked({"opted_out": True, "ignored": False})
    assert "excluded" in Profile.untracked({"opted_out": False, "ignored": True})
    # compare must use the same check as the dashboard
    import inspect

    assert "self.untracked(" in inspect.getsource(Profile.compare.callback)


async def test_images_are_read_whole_not_just_the_first_chunk():
    from bot.render import read_capped

    class Stream:  # what aiohttp hands over: the body in pieces
        def __init__(self, parts):
            self.parts = parts

        async def iter_chunked(self, _n):
            for p in self.parts:
                yield p

    assert await read_capped(Stream([b"a" * 3010, b"b" * 83377]), 100_000) == (
        b"a" * 3010 + b"b" * 83377
    )
    assert await read_capped(Stream([b"x" * 60, b"x" * 60]), 100) is None
