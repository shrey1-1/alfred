"""Rank cards, leaderboards, activity cards and charts, drawn locally with Pillow.

slug sent this data to its own private render service (api.slug.lat). Alfred draws
the images itself: the only network use is downloading avatars and server icons
from Discord's CDN. `RenderSession` accepts the same requests slug's code made, so
the ported call sites only swap their HTTP session for it.
"""

from __future__ import annotations

import asyncio
import io
import logging
import re
from functools import lru_cache
from urllib.parse import urlsplit

import aiohttp
from PIL import Image, ImageDraw, ImageFont

log = logging.getLogger(__name__)

BG = (30, 31, 34)
CARD = (43, 45, 49)
TEXT = (242, 243, 245)
MUTED = (181, 186, 193)
GRID = (63, 65, 71)
ACCENT = (88, 101, 242)
SERIES = [(88, 101, 242), (87, 242, 135), (254, 231, 92), (237, 66, 69)]
MEDALS = {1: (255, 196, 0), 2: (200, 205, 212), 3: (205, 127, 50)}

CDN_HOSTS = {"cdn.discordapp.com", "media.discordapp.net"}
MAX_IMAGE_BYTES = 4 * 1024 * 1024


# --- helpers ---------------------------------------------------------------


@lru_cache(maxsize=32)
def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size=size)  # bundled with Pillow; no system fonts needed


def plain(value) -> str:
    """slug's payloads carry a little HTML (<strong>); images just need the text.
    Pillow's built-in font has no "•" or "…", so those become "·" and "..."."""
    text = re.sub(r"<[^>]+>", "", str(value if value is not None else ""))
    return text.replace("•", "·").replace("…", "...")


def short(n: float) -> str:
    """12345 -> 12.3k, for axis labels."""
    for size, suffix in ((1e9, "b"), (1e6, "m"), (1e3, "k")):
        if abs(n) >= size:
            return f"{n / size:.1f}{suffix}"
    return f"{n:.0f}" if n == int(n) else f"{n:.1f}"


def color(value, default):
    if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return tuple(int(value[i : i + 2], 16) for i in (1, 3, 5))
    return default


def fit(draw: ImageDraw.ImageDraw, text: str, size: int, width: int) -> str:
    """Shorten `text` with an ellipsis until it fits in `width` pixels."""
    text = plain(text)
    if draw.textlength(text, font=font(size)) <= width:
        return text
    while text and draw.textlength(text + "...", font=font(size)) > width:
        text = text[:-1]
    return text + "..."


async def fetch_image(url: str | None) -> Image.Image | None:
    """An avatar or icon from Discord's CDN, or None. Other hosts are never contacted."""
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in CDN_HOSTS:
        return None
    try:
        timeout = aiohttp.ClientTimeout(total=5)
        async with aiohttp.ClientSession(timeout=timeout) as session, session.get(url) as resp:
            if resp.status != 200:
                return None
            data = await resp.content.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            return None
        img = Image.open(io.BytesIO(data))
        img.seek(0)  # first frame of animated avatars
        return img.convert("RGBA")
    except Exception:  # noqa: BLE001 - a missing picture becomes a placeholder
        return None


def circle(img: Image.Image | None, size: int, letter: str = "?") -> Image.Image:
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    if img is None:
        fill = Image.new("RGBA", (size, size), ACCENT + (255,))
        d = ImageDraw.Draw(fill)
        d.text(
            (size / 2, size / 2),
            (letter or "?")[:1].upper(),
            font=font(size // 2),
            fill=TEXT,
            anchor="mm",
        )
        img = fill
    out.paste(img.resize((size, size)), (0, 0), mask)
    return out


def png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def chart(draw: ImageDraw.ImageDraw, box, dates: list, datasets: list[dict]) -> None:
    """Line chart in `box` (x0, y0, x1, y1) with y-axis labels left of it."""
    x0, y0, x1, y1 = box
    values = [float(v or 0) for d in datasets for v in d.get("data") or []]
    top = max(values, default=0) or 1
    for i in range(5):
        y = y1 - (y1 - y0) * i / 4
        draw.line((x0, y, x1, y), fill=GRID, width=1)
        draw.text((x0 - 8, y), short(top * i / 4), font=font(13), fill=MUTED, anchor="rm")
    n = max((len(d.get("data") or []) for d in datasets), default=0)
    if n == 0:
        draw.text(
            ((x0 + x1) / 2, (y0 + y1) / 2), "No data yet", font=font(20), fill=MUTED, anchor="mm"
        )
        return
    step = (x1 - x0) / max(n - 1, 1)
    for idx, d in enumerate(datasets):
        fill = color(d.get("color"), SERIES[idx % len(SERIES)])
        pts = [
            (x0 + i * step, y1 - (y1 - y0) * float(v or 0) / top)
            for i, v in enumerate(d.get("data") or [])
        ]
        if len(pts) > 1:
            draw.line(pts, fill=fill, width=3, joint="curve")
        if len(pts) <= 31:
            for x, y in pts:
                draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=fill)
    every = max(1, len(dates) // 7)
    for i in range(0, len(dates), every):
        draw.text((x0 + i * step, y1 + 10), plain(dates[i]), font=font(13), fill=MUTED, anchor="mt")


def legend(draw: ImageDraw.ImageDraw, x: int, y: int, datasets: list[dict]) -> None:
    for idx, d in enumerate(datasets):
        fill = color(d.get("color"), SERIES[idx % len(SERIES)])
        draw.rounded_rectangle((x, y - 6, x + 12, y + 6), 3, fill=fill)
        label = plain(d.get("label", ""))
        draw.text((x + 18, y), label, font=font(15), fill=MUTED, anchor="lm")
        x += 40 + int(draw.textlength(label, font=font(15)))


def header(im: Image.Image, draw, icon, title: str, subtitle: str, width: int) -> None:
    im.alpha_composite(circle(icon, 64, title), (32, 28))
    draw.text((112, 42), fit(draw, title, 30, width - 150), font=font(30), fill=TEXT, anchor="lm")
    draw.text(
        (112, 76), fit(draw, subtitle, 16, width - 150), font=font(16), fill=MUTED, anchor="lm"
    )


def tiles(draw, y: int, stats: list[tuple[str, str]], width: int) -> None:
    if not stats:
        return
    gap, x = 16, 32
    w = (width - 64 - gap * (len(stats) - 1)) / len(stats)
    for label, value in stats:
        draw.rounded_rectangle((x, y, x + w, y + 70), 12, fill=CARD)
        draw.text(
            (x + 16, y + 22),
            fit(draw, label.upper(), 13, int(w) - 32),
            font=font(13),
            fill=MUTED,
            anchor="lm",
        )
        draw.text(
            (x + 16, y + 48),
            fit(draw, value, 24, int(w) - 32),
            font=font(24),
            fill=TEXT,
            anchor="lm",
        )
        x += w + gap


# --- images ------------------------------------------------------------------


def rank_card(
    name: str, handle: str, avatar, level: int, xp: int, needed: int, rank: int, total_xp: int
) -> bytes:
    w, h = 900, 260
    im = Image.new("RGBA", (w, h), BG + (255,))
    draw = ImageDraw.Draw(im)
    draw.rounded_rectangle((12, 12, w - 12, h - 12), 24, fill=CARD)
    im.alpha_composite(circle(avatar, 176, name), (40, 42))
    draw.text((248, 72), fit(draw, name, 38, 380), font=font(38), fill=TEXT, anchor="lm")
    draw.text((248, 112), fit(draw, handle, 20, 380), font=font(20), fill=MUTED, anchor="lm")
    draw.text((w - 44, 72), f"LEVEL {level}", font=font(34), fill=ACCENT, anchor="rm")
    draw.text((w - 44, 112), f"RANK #{rank}", font=font(22), fill=TEXT, anchor="rm")
    x0, y0, x1, y1 = 248, 176, w - 44, 208
    draw.rounded_rectangle((x0, y0, x1, y1), 16, fill=GRID)
    frac = max(0.0, min(1.0, xp / needed)) if needed else 0.0
    if frac > 0:
        draw.rounded_rectangle((x0, y0, x0 + max(32, (x1 - x0) * frac), y1), 16, fill=ACCENT)
    draw.text((x0, 152), f"{total_xp:,} total XP", font=font(16), fill=MUTED, anchor="lm")
    draw.text((x1, 152), f"{xp:,} / {needed:,} XP", font=font(18), fill=TEXT, anchor="rm")
    return png(im)


def leaderboard(payload: dict, avatars: list) -> bytes:
    users = payload.get("users") or []
    w, row = 900, 92
    top = 110 if (payload.get("title") or payload.get("subtitle")) else 28
    h = top + row * max(len(users), 1) + 24
    im = Image.new("RGBA", (w, h), BG + (255,))
    draw = ImageDraw.Draw(im)
    if top > 28:
        draw.text(
            (32, 46),
            fit(draw, payload.get("title") or "Leaderboard", 30, w - 64),
            font=font(30),
            fill=TEXT,
            anchor="lm",
        )
        draw.text(
            (32, 80),
            fit(draw, payload.get("subtitle", ""), 16, w - 64),
            font=font(16),
            fill=MUTED,
            anchor="lm",
        )
    if not users:
        draw.text((w / 2, top + row / 2), "Nobody here yet", font=font(20), fill=MUTED, anchor="mm")
    for i, u in enumerate(users):
        y = top + i * row
        draw.rounded_rectangle((24, y, w - 24, y + row - 12), 14, fill=CARD)
        mid = y + (row - 12) / 2
        rank = int(u.get("rank") or i + 1)
        draw.text((64, mid), f"#{rank}", font=font(24), fill=MEDALS.get(rank, MUTED), anchor="mm")
        im.alpha_composite(
            circle(avatars[i] if i < len(avatars) else None, 56, u.get("username", "")),
            (100, int(mid - 28)),
        )
        draw.text(
            (172, mid - 12),
            fit(draw, u.get("username", ""), 22, 420),
            font=font(22),
            fill=TEXT,
            anchor="lm",
        )
        draw.text(
            (172, mid + 14),
            fit(draw, u.get("details", ""), 15, 420),
            font=font(15),
            fill=MUTED,
            anchor="lm",
        )
        draw.text(
            (w - 48, mid - 10),
            fit(draw, u.get("value", ""), 24, 240),
            font=font(24),
            fill=TEXT,
            anchor="rm",
        )
        draw.text(
            (w - 48, mid + 16),
            fit(draw, u.get("label", ""), 13, 240),
            font=font(13),
            fill=MUTED,
            anchor="rm",
        )
    return png(im)


def line_chart(title: str, subtitle: str, stats, dates, datasets, icon=None) -> bytes:
    w, h = 1000, 600
    im = Image.new("RGBA", (w, h), BG + (255,))
    draw = ImageDraw.Draw(im)
    header(im, draw, icon, title, subtitle, w)
    tiles(draw, 112, [(plain(a), plain(b)) for a, b in stats][:4], w)
    chart(draw, (84, 216, w - 40, h - 80), list(dates or []), datasets)
    legend(draw, 84, h - 32, datasets)
    return png(im)


def activity(payload: dict, icon, *, user: bool) -> bytes:
    w, h = 1000, 700
    im = Image.new("RGBA", (w, h), BG + (255,))
    draw = ImageDraw.Draw(im)
    if user:
        title = payload.get("global_name") or payload.get("username", "")
        sub = (
            f"@{payload.get('username', '')} • joined {payload.get('joined_on', '?')} • "
            f"messages #{payload.get('msg_rank', '?')} • voice #{payload.get('voice_rank', '?')}"
        )
    else:
        title = payload.get("guild_name", "")
        created, added = payload.get("created_on", "?"), payload.get("invited_on", "?")
        sub = f"created {created} • Alfred added {added}"
    header(im, draw, icon, title, sub, w)

    rows = [("Messages", payload.get("messages") or {}), ("Voice", payload.get("voice") or {})]
    if not user:
        rows.append(("Contributors", payload.get("contributors") or {}))
    col = [260, 470, 680]
    for j, label in enumerate(("1 day", "7 days", "14 days")):
        draw.text((col[j], 124), label.upper(), font=font(13), fill=MUTED, anchor="lm")
    for i, (label, vals) in enumerate(rows):
        y = 150 + i * 44
        draw.rounded_rectangle((32, y, w - 32, y + 36), 10, fill=CARD)
        draw.text((52, y + 18), label, font=font(18), fill=TEXT, anchor="lm")
        for j, key in enumerate(("d1", "d7", "d14")):
            draw.text(
                (col[j], y + 18), plain(vals.get(key, "0")), font=font(18), fill=TEXT, anchor="lm"
            )

    dates = payload.get("dates") or []
    cy = 150 + len(rows) * 44 + 40
    for k, (label, key, fill) in enumerate(
        (("Messages", "message_chart", SERIES[0]), ("Voice hours", "voice_chart", SERIES[1]))
    ):
        x0 = 84 + k * 480
        draw.text((x0 - 52, cy - 14), label, font=font(16), fill=MUTED, anchor="lm")
        series = [{"data": payload.get(key) or [], "color": "#{:02x}{:02x}{:02x}".format(*fill)}]
        chart(draw, (x0, cy + 14, x0 + 400, cy + 220), dates, series)

    top = payload.get("top_channels") if user else payload.get("top_members")
    ty = cy + 270
    draw.text(
        (32, ty), "Top channels" if user else "Top members", font=font(16), fill=MUTED, anchor="lm"
    )
    x = 32
    for entry in (top or [])[:4]:
        text = f"{plain(entry.get('name', ''))} · {plain(entry.get('value', ''))}"
        text = fit(draw, text, 16, 210)
        draw.rounded_rectangle((x, ty + 16, x + 226, ty + 52), 10, fill=CARD)
        draw.text((x + 12, ty + 34), text, font=font(16), fill=TEXT, anchor="lm")
        x += 238
    return png(im)


# --- what slug's call sites ask for ----------------------------------------------


async def render(endpoint: str, payload: dict) -> bytes:
    """Draw what slug's render API drew for `endpoint` (the path after /render/)."""
    p = payload
    if endpoint == "activity/leaderboard":
        avatars = await asyncio.gather(
            *(fetch_image(u.get("avatar_url")) for u in p.get("users") or [])
        )
        return await asyncio.to_thread(leaderboard, p, list(avatars))
    if endpoint in ("activity/server", "activity/user"):
        user = endpoint.endswith("user")
        icon = await fetch_image(p.get("avatar_url") if user else p.get("guild_icon"))
        return await asyncio.to_thread(activity, p, icon, user=user)
    if endpoint == "activity/channel":
        datasets = [
            {"label": "Messages", "data": p.get("messages") or []},
            {"label": "Contributors", "data": p.get("contributors") or []},
        ]
        stats = [("Messages", p.get("total_msgs", "0"))]
        return await asyncio.to_thread(
            line_chart,
            f"#{p.get('channel_name', '')}",
            p.get("guild_name", ""),
            stats,
            p.get("dates"),
            datasets,
        )
    if endpoint == "activity/chart/overview":
        icon = await fetch_image(p.get("guild_icon"))
        stats = [(p.get("stat_label", ""), p.get("total_stat", ""))]
        datasets = [{"label": p.get("stat_label", "").title(), "data": p.get("series") or []}]
        return await asyncio.to_thread(
            line_chart,
            p.get("title", ""),
            p.get("subtitle", ""),
            stats,
            p.get("dates"),
            datasets,
            icon,
        )
    if endpoint == "activity/chart/status":
        icon = await fetch_image(p.get("guild_icon"))
        # slug's "status" numbers count members in voice channels, not online status
        stats = [("Avg in voice", p.get("avg_online", "0"))]
        datasets = [{"label": "In voice", "data": p.get("online") or []}]
        return await asyncio.to_thread(
            line_chart,
            "Voice presence",
            p.get("guild_name", ""),
            stats,
            p.get("dates"),
            datasets,
            icon,
        )
    if endpoint == "activity/chart/members":
        stats = [(s.get("label", ""), s.get("value", "")) for s in p.get("stats") or []]
        return await asyncio.to_thread(
            line_chart, p.get("title", ""), "", stats, p.get("dates"), p.get("datasets") or []
        )
    raise ValueError(f"unknown render endpoint {endpoint!r}")


class _Response:
    def __init__(self, status: int, data: bytes):
        self.status, self._data = status, data

    async def read(self) -> bytes:
        return self._data


class _Request:
    def __init__(self, url: str, payload: dict):
        # "render://activity/user", or slug's full ".../render/activity/user" URL
        self.endpoint = url.removeprefix("render://").split("/render/", 1)[-1].strip("/")
        self.payload = payload

    async def __aenter__(self) -> _Response:
        try:
            return _Response(200, await render(self.endpoint, self.payload))
        except Exception:  # noqa: BLE001 - callers show "failed to render" on non-200
            log.exception("render %s failed", self.endpoint)
            return _Response(500, b"")

    async def __aexit__(self, *exc) -> bool:
        return False


class RenderSession:
    """Stand-in for the aiohttp session slug used to call its render API:
    `async with RenderSession() as s: async with s.post("render://activity/user", json=...)`.
    Same request and response shape; drawn here, nothing is sent anywhere."""

    async def __aenter__(self) -> RenderSession:
        return self

    async def __aexit__(self, *exc) -> bool:
        return False

    def post(self, url: str, json: dict | None = None) -> _Request:
        return _Request(url, json or {})
