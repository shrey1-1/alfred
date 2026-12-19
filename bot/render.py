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
import unicodedata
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


# DejaVu Sans (Debian's fonts-dejavu-core, installed in the Dockerfile; Arch path for
# local runs). Pillow's own font is the fallback; it lacks accents, so they'd be dropped.
FONT_DIRS = ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/TTF")


@lru_cache(maxsize=64)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for folder in FONT_DIRS:
        try:
            return ImageFont.truetype(f"{folder}/{name}", size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _glyph(ch: str) -> bytes:
    im = Image.new("L", (40, 40))
    ImageDraw.Draw(im).text((4, 4), ch, font=font(20), fill=255)
    return im.tobytes()


@lru_cache(maxsize=1)
def _missing_glyph() -> bytes:
    return _glyph("\U0010fffd")  # never assigned, so the font draws its "missing" box


@lru_cache(maxsize=4096)
def drawable(ch: str) -> bool:
    """Whether Pillow's built-in font has `ch` (it has no emoji; they'd show as boxes)."""
    if ord(ch) < 128:
        return True
    if unicodedata.category(ch) in ("Cf", "Mn", "Sk"):  # joiners, variation selectors, skin tones
        return False
    return _glyph(ch) != _missing_glyph()


def plain(value) -> str:
    """The text an image can show: slug's bits of HTML (<strong>) removed, "•" and "…"
    swapped for "·" and "..." (the font lacks them), and emoji or any other character
    the font can't draw dropped rather than drawn as a box."""
    text = re.sub(r"<[^>]+>", "", str(value if value is not None else ""))
    text = text.replace("•", "·").replace("…", "...")
    text = "".join(ch for ch in text if drawable(ch))
    return re.sub(r"\s{2,}", " ", text).strip()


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


def fit(draw: ImageDraw.ImageDraw, text: str, size: int, width: int, bold: bool = False) -> str:
    """Shorten `text` with an ellipsis until it fits in `width` pixels."""
    text, f = plain(text), font(size, bold)
    if draw.textlength(text, font=f) <= width:
        return text
    while text and draw.textlength(text + "...", font=f) > width:
        text = text[:-1]
    return text + "..."


async def read_capped(stream, limit: int) -> bytes | None:
    """The whole body, or None past `limit` bytes. (`stream.read(n)` returns only what
    has arrived so far, which cut every image bigger than one network chunk short.)"""
    data = bytearray()
    async for chunk in stream.iter_chunked(64 * 1024):
        data += chunk
        if len(data) > limit:
            return None
    return bytes(data)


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
            data = await read_capped(resp.content, MAX_IMAGE_BYTES)
        if data is None:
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
            (plain(letter) or "?")[:1].upper(),  # an emoji-only name gets "?"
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


def _banner(im: Image.Image, height: int, left, right) -> None:
    """Horizontal gradient across the top of the card."""
    draw = ImageDraw.Draw(im)
    w = im.width
    for x in range(w):
        t = x / max(w - 1, 1)
        draw.line(
            (x, 0, x, height),
            fill=tuple(int(a + (b - a) * t) for a, b in zip(left, right, strict=True)),
        )


def sparkline(im: Image.Image, box, values, line_color) -> None:
    """Small filled line chart without axes, for stat cards."""
    x0, y0, x1, y1 = box
    values = [float(v or 0) for v in values or []]
    draw = ImageDraw.Draw(im)
    if len(values) < 2 or not any(values):
        draw.line((x0, y1, x1, y1), fill=GRID, width=2)
        return
    top = max(values)
    step = (x1 - x0) / (len(values) - 1)
    pts = [(x0 + i * step, y1 - (y1 - y0) * v / top) for i, v in enumerate(values)]
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).polygon([(x0, y1), *pts, (x1, y1)], fill=line_color + (60,))
    im.alpha_composite(layer)
    draw.line(pts, fill=line_color, width=3, joint="curve")
    x, y = pts[-1]
    draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=line_color)


def _pill(draw, right: int, y: int, label: str, value: str, tint) -> int:
    """A rounded badge ending at x=`right`; returns its left edge."""
    text_w = draw.textlength(label, font=font(13)) + draw.textlength(value, font=font(18, True))
    left = int(right - text_w - 44)
    draw.rounded_rectangle((left, y, right, y + 36), 18, fill=CARD)
    draw.text((left + 16, y + 18), label, font=font(13), fill=MUTED, anchor="lm")
    draw.text((right - 16, y + 18), value, font=font(18, True), fill=tint, anchor="rm")
    return left


def user_card(payload: dict, avatar) -> bytes:
    """Profile-style card for ?user / ?me: banner, avatar, ranks, stat cards, top channels."""
    w, h = 1000, 660
    im = Image.new("RGBA", (w, h), BG + (255,))
    _banner(im, 140, ACCENT, (36, 40, 110))
    draw = ImageDraw.Draw(im)

    name = plain(payload.get("global_name")) or plain(payload.get("username")) or "Member"
    ring = Image.new("RGBA", (148, 148), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse((0, 0, 147, 147), fill=BG + (255,))
    im.alpha_composite(ring, (36, 70))
    im.alpha_composite(circle(avatar, 136, name), (42, 76))
    draw.text(
        (200, 176), fit(draw, name, 34, 420, bold=True), font=font(34, True), fill=TEXT, anchor="ls"
    )
    draw.text(
        (200, 206),
        fit(draw, "@" + plain(payload.get("username")), 18, 420),
        font=font(18),
        fill=MUTED,
        anchor="ls",
    )

    right = w - 40
    for label, key in (("VOICE RANK", "voice_rank"), ("MESSAGE RANK", "msg_rank")):
        rank = plain(payload.get(key)) or "?"
        tint = MEDALS.get(int(rank), TEXT) if rank.isdigit() else TEXT
        right = _pill(draw, right, 156, label + "  ", f"#{rank}", tint) - 12

    joined, created = (
        plain(payload.get("joined_on")) or "?",
        plain(payload.get("created_on")) or "?",
    )
    draw.text(
        (40, 254),
        f"Joined the server {joined}   ·   Account created {created}",
        font=font(15),
        fill=MUTED,
        anchor="lm",
    )

    cards = (
        ("MESSAGES", payload.get("messages") or {}, payload.get("message_chart"), SERIES[0]),
        ("VOICE", payload.get("voice") or {}, payload.get("voice_chart"), SERIES[1]),
    )
    for i, (label, vals, series, tint) in enumerate(cards):
        x0, y0 = 40 + i * 470, 284
        x1, y1 = x0 + 450, y0 + 180
        draw.rounded_rectangle((x0, y0, x1, y1), 18, fill=CARD)
        draw.text((x0 + 24, y0 + 30), label, font=font(13, True), fill=MUTED, anchor="lm")
        draw.text(
            (x0 + 24, y0 + 78),
            plain(vals.get("d7", "0")),
            font=font(40, True),
            fill=TEXT,
            anchor="lm",
        )
        draw.text((x0 + 24, y0 + 114), "last 7 days", font=font(13), fill=MUTED, anchor="lm")
        sub = f"today {plain(vals.get('d1', '0'))}   ·   14 days {plain(vals.get('d14', '0'))}"
        draw.text((x0 + 24, y0 + 150), sub, font=font(14), fill=MUTED, anchor="lm")
        sparkline(im, (x0 + 230, y0 + 40, x1 - 24, y1 - 40), series, tint)
        draw = ImageDraw.Draw(im)

    draw.text((40, 500), "TOP CHANNELS", font=font(13, True), fill=MUTED, anchor="lm")
    channels = (payload.get("top_channels") or [])[:3]
    if not channels:
        draw.text((40, 540), "No activity yet", font=font(16), fill=MUTED, anchor="lm")
    for i, ch in enumerate(channels):
        x0 = 40 + i * 310
        draw.rounded_rectangle((x0, 520, x0 + 296, 600), 16, fill=CARD)
        draw.text(
            (x0 + 22, 560),
            f"#{i + 1}",
            font=font(20, True),
            fill=MEDALS.get(i + 1, MUTED),
            anchor="lm",
        )
        kind = "voice" if ch.get("is_voice") else "#"
        label = plain(ch.get("name")) or "unknown"
        label = f"{label} (voice)" if kind == "voice" else f"#{label}"
        draw.text((x0 + 66, 546), fit(draw, label, 17, 210), font=font(17), fill=TEXT, anchor="lm")
        draw.text(
            (x0 + 66, 574),
            fit(draw, ch.get("value", ""), 14, 210),
            font=font(14),
            fill=MUTED,
            anchor="lm",
        )
    draw.text((w - 40, h - 26), "Alfred · activity", font=font(12), fill=GRID, anchor="rm")
    return png(im)


def price_chart(
    prices: list[float], labels: list[str], line_hex: str, width: int = 900, height: int = 320
) -> bytes:
    """Share price history: filled line, high and low marked, dollar axis.
    (slug's shares module drew this with matplotlib and numpy.)"""
    im = Image.new("RGBA", (width, height), (18, 18, 20, 255))
    draw = ImageDraw.Draw(im)
    x0, y0, x1, y1 = 92, 34, width - 28, height - 48
    low, high = min(prices), max(prices)
    pad = (high - low) * 0.12 or max(abs(high) * 0.05, 1.0)
    lo, hi = low - pad, high + pad
    line = color(line_hex, ACCENT)
    for i in range(5):
        y = y1 - (y1 - y0) * i / 4
        draw.line((x0, y, x1, y), fill=(42, 43, 48), width=1)
        draw.text(
            (x0 - 10, y),
            f"${int(lo + (hi - lo) * i / 4):,}",
            font=font(13),
            fill=MUTED,
            anchor="rm",
        )
    step = (x1 - x0) / max(len(prices) - 1, 1)
    pts = [(x0 + i * step, y1 - (y1 - y0) * (v - lo) / (hi - lo)) for i, v in enumerate(prices)]
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).polygon([(pts[0][0], y1), *pts, (pts[-1][0], y1)], fill=line + (40,))
    im.alpha_composite(layer)
    draw = ImageDraw.Draw(im)
    if len(pts) > 1:
        draw.line(pts, fill=line, width=3, joint="curve")
    if len(pts) <= 40:
        for x, y in pts:
            draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=TEXT, outline=line, width=2)
    hi_i, lo_i = prices.index(high), prices.index(low)
    draw.text(
        (pts[hi_i][0], pts[hi_i][1] - 12),
        f"${int(high):,}",
        font=font(13, True),
        fill=TEXT,
        anchor="mb",
    )
    if lo_i != hi_i:
        draw.text(
            (pts[lo_i][0], pts[lo_i][1] + 12),
            f"${int(low):,}",
            font=font(13),
            fill=MUTED,
            anchor="mt",
        )
    for i, label in enumerate(labels):
        if label:
            draw.text((x0 + i * step, y1 + 14), label, font=font(12), fill=MUTED, anchor="mt")
    return png(im)


PIECES = {"k": "♚", "q": "♛", "r": "♜", "b": "♝", "n": "♞", "p": "♟"}


def chess_board(pieces: dict[int, str], square: int = 64) -> bytes:
    """A chess board from {square index (a1=0 .. h8=63): piece symbol ("K", "q"...)}.
    slug linked an outside site (fen-to-image.com) to draw it."""
    margin = 24
    size = square * 8 + margin * 2
    im = Image.new("RGBA", (size, size), (49, 46, 43, 255))
    draw = ImageDraw.Draw(im)
    light, dark = (240, 217, 181), (181, 136, 99)
    for sq in range(64):
        f, r = sq % 8, sq // 8
        x, y = margin + f * square, margin + (7 - r) * square
        draw.rectangle((x, y, x + square - 1, y + square - 1), fill=light if (f + r) % 2 else dark)
        symbol = pieces.get(sq)
        if symbol:
            white = symbol.isupper()
            draw.text(
                (x + square / 2, y + square / 2 + 2),
                PIECES[symbol.lower()],
                font=font(int(square * 0.8)),
                fill=(250, 250, 250) if white else (25, 25, 25),
                stroke_width=2,
                stroke_fill=(25, 25, 25) if white else (235, 235, 235),
                anchor="mm",
            )
    for i in range(8):
        c = margin + i * square + square / 2
        draw.text((c, size - margin / 2), "abcdefgh"[i], font=font(13), fill=MUTED, anchor="mm")
        draw.text(
            (margin / 2, margin + (7 - i) * square + square / 2),
            str(i + 1),
            font=font(13),
            fill=MUTED,
            anchor="mm",
        )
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
    if endpoint == "activity/user":
        return await asyncio.to_thread(user_card, p, await fetch_image(p.get("avatar_url")))
    if endpoint == "activity/server":
        return await asyncio.to_thread(
            activity, p, await fetch_image(p.get("guild_icon")), user=False
        )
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
