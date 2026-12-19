"""Draws the /user dashboard with Pillow.

Everything is drawn at SCALE times the output size and shrunk once at the end: that
is what smooths Pillow's otherwise jagged circles, arcs and rounded corners.
Coordinates below are in output pixels; `Canvas` scales them.
"""

from __future__ import annotations

import colorsys
import math
from datetime import date, timedelta
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from bot.render import circle, plain, png
from bot.render import font as fallback_font

from .data import PERIODS, WEEKDAYS, percent_above

W = 1600
SCALE = 2
PAD = 40
GAP = 24
BG = (13, 14, 19)
TEXT = (240, 242, 248)
MUTED = (148, 154, 170)
FAINT = (88, 93, 108)
EMPTY = (34, 36, 46)  # "no data" cells and unfilled tracks
GOOD, BAD = (87, 214, 141), (240, 98, 98)
INTER = "/usr/share/fonts/opentype/inter/Inter-{}.otf"  # Debian fonts-inter
WEIGHTS = {400: "Regular", 500: "Medium", 600: "SemiBold", 700: "Bold", 800: "ExtraBold"}
TABS = {
    "overview": "Overview",
    "text": "Text activity",
    "voice": "Voice activity",
    "level": "Level & XP",
    "achievements": "Achievements",
    "rankings": "Rankings",
    "history": "Activity history",
}


@lru_cache(maxsize=128)
def ifont(size: int, weight: int = 400) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(INTER.format(WEIGHTS[weight]), size * SCALE)
    except OSError:
        return fallback_font(size * SCALE, bold=weight >= 600)


# --- colour --------------------------------------------------------------------


def accent_from(img: Image.Image | None) -> tuple[int, int, int]:
    """The most vivid of an avatar's main colours, brightened enough to read on dark."""
    if img is None:
        return (124, 108, 255)
    small = img.convert("RGB").resize((48, 48))
    best, score = (124, 108, 255), -1.0
    for count, rgb in small.quantize(6).convert("RGB").getcolors(48 * 48) or []:
        h, lum, s = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
        value = s * (1 - abs(lum - 0.55)) * math.sqrt(count)
        if value > score:
            score, best = value, rgb
    h, lum, s = colorsys.rgb_to_hls(*(c / 255 for c in best))
    if s < 0.18:  # a grey avatar: fall back to a calm violet
        return (124, 108, 255)
    r, g, b = colorsys.hls_to_rgb(h, min(max(lum, 0.55), 0.68), max(s, 0.55))
    return int(r * 255), int(g * 255), int(b * 255)


def shift(rgb, hue: float = 0.0, light: float = 0.0) -> tuple[int, int, int]:
    h, lum, s = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
    r, g, b = colorsys.hls_to_rgb((h + hue) % 1, min(1, max(0, lum + light)), s)
    return int(r * 255), int(g * 255), int(b * 255)


def mix(a, b, t: float) -> tuple[int, int, int]:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def palette(accent, n: int) -> list[tuple[int, int, int]]:
    """n colours that sit well together, starting at the accent and turning around the hue wheel."""
    return [shift(accent, hue=i * 0.11, light=-0.04 * (i % 2)) for i in range(n)]


# --- formatting ----------------------------------------------------------------


def num(n: float) -> str:
    n = float(n)
    for size, suffix in ((1e9, "B"), (1e6, "M"), (1e4, "k")):
        if abs(n) >= size:
            return f"{n / size:.1f}".rstrip("0").rstrip(".") + suffix
    return f"{n:,.0f}" if n == int(n) else f"{n:,.1f}"


def hours(seconds: float) -> str:
    h = seconds / 3600
    if h >= 100:
        return f"{h:,.0f}h"
    if h >= 1:
        return f"{h:.1f}h"
    return f"{seconds / 60:.0f}m"


def day(d: date | None) -> str:
    return d.strftime("%b %-d, %Y") if d else "—"


# --- canvas --------------------------------------------------------------------


class Canvas:
    """Content goes on a transparent layer taller than any tab; `finish` crops it to
    where the content ended and lays it over the background, so no height is guessed."""

    def __init__(self, accent, height: int = 1800):
        self.accent = accent
        self.im = Image.new("RGBA", (W * SCALE, height * SCALE), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im, "RGBA")  # "RGBA": translucent fills blend

    def _background(self, size) -> Image.Image:
        # two soft glows of the accent over the dark base
        bg = Image.new("RGBA", size, BG + (255,))
        glow = Image.new("RGBA", size, (0, 0, 0, 0))
        g = ImageDraw.Draw(glow)
        w, h = size
        g.ellipse((-w * 0.25, -h * 0.35, w * 0.55, h * 0.45), fill=self.accent + (46,))
        g.ellipse((w * 0.6, h * 0.55, w * 1.3, h * 1.3), fill=shift(self.accent, 0.12) + (30,))
        glow = glow.resize((w // 16, h // 16)).filter(ImageFilter.GaussianBlur(10)).resize((w, h))
        bg.alpha_composite(glow)
        return bg

    @staticmethod
    def s(v):
        if isinstance(v, (tuple, list)):
            return tuple(x * SCALE for x in v)
        return v * SCALE

    def cards(self, boxes, radius: int = 22) -> None:
        """Rounded glass cards with one soft shadow pass under all of them."""
        shadow = Image.new("RGBA", self.im.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(shadow)
        for x0, y0, x1, y1 in boxes:
            sd.rounded_rectangle(
                self.s((x0, y0 + 8, x1, y1 + 8)), self.s(radius), fill=(0, 0, 0, 120)
            )
        self.im.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14 * SCALE)))
        layer = Image.new("RGBA", self.im.size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        for box in boxes:
            ld.rounded_rectangle(
                self.s(box),
                self.s(radius),
                fill=(255, 255, 255, 11),
                outline=(255, 255, 255, 26),
                width=SCALE,
            )
        self.im.alpha_composite(layer)
        self.d = ImageDraw.Draw(self.im, "RGBA")

    def text(self, xy, s, size, weight=400, fill=TEXT, anchor="la") -> None:
        self.d.text(self.s(xy), plain(s), font=ifont(size, weight), fill=fill, anchor=anchor)

    def width(self, s, size, weight=400) -> float:
        return self.d.textlength(plain(s), font=ifont(size, weight)) / SCALE

    def fit(self, s, size, weight, max_w) -> str:
        s = plain(s)
        if self.width(s, size, weight) <= max_w:
            return s
        while s and self.width(s + "...", size, weight) > max_w:
            s = s[:-1]
        return s + "..."

    def rect(self, box, radius=0, fill=None, outline=None, width=1) -> None:
        box = self.s(box)
        if box[2] <= box[0] or box[3] <= box[1]:
            return
        self.d.rounded_rectangle(
            box, self.s(radius), fill=fill, outline=outline, width=width * SCALE
        )

    def gradient_rect(self, box, radius, left, right) -> None:
        x0, y0, x1, y1 = (int(v) for v in self.s(box))
        if x1 - x0 < 2 or y1 - y0 < 2:
            return
        band = Image.new("RGBA", (x1 - x0, 1))
        for x in range(x1 - x0):
            band.putpixel((x, 0), mix(left, right, x / max(1, x1 - x0 - 1)) + (255,))
        band = band.resize((x1 - x0, y1 - y0))
        mask = Image.new("L", band.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            (0, 0, *band.size), min(self.s(radius), (y1 - y0) // 2), fill=255
        )
        self.im.paste(band, (x0, y0), mask)

    def card_title(self, box, title, sub=None) -> None:
        self.text((box[0] + 24, box[1] + 20), title, 20, 600)
        if sub:
            self.text((box[2] - 24, box[1] + 22), sub, 15, 400, MUTED, "ra")

    def finish(self, bottom: float) -> bytes:
        h = int(bottom) * SCALE
        bg = self._background((self.im.width, h))
        bg.alpha_composite(self.im.crop((0, 0, self.im.width, h)))
        return png(bg.resize((W, int(bottom)), Image.LANCZOS))


# --- header & footer -----------------------------------------------------------

HEADER = 250


def header(c: Canvas, info: dict, tab: str, period: str) -> None:
    accent = c.accent
    x0, y0, x1, y1 = PAD, PAD, W - PAD, PAD + HEADER
    banner = info.get("banner")
    bw, bh = (int(v) for v in c.s((x1 - x0, y1 - y0)))
    if banner is not None:
        ratio = max(bw / banner.width, bh / banner.height)
        art = banner.resize((math.ceil(banner.width * ratio), math.ceil(banner.height * ratio)))
        left, top = (art.width - bw) // 2, (art.height - bh) // 2
        art = art.crop((left, top, left + bw, top + bh)).filter(ImageFilter.GaussianBlur(4 * SCALE))
        art.alpha_composite(Image.new("RGBA", art.size, BG + (150,)))
    else:
        art = Image.new("RGBA", (bw, bh))
        for x in range(0, bw, 4):  # accent -> neighbour hue, dimmed
            t = x / bw
            ImageDraw.Draw(art).rectangle(
                (x, 0, x + 4, bh),
                fill=mix(shift(accent, -0.03, -0.18), shift(accent, 0.1, -0.3), t) + (255,),
            )
    # darken toward the bottom-left where the text sits
    fade = Image.new("L", (1, 256))
    for i in range(256):
        fade.putpixel((0, i), int(i * 0.55))
    shade = Image.new("RGBA", art.size, BG + (0,))
    shade.putalpha(fade.resize(art.size))
    art.alpha_composite(shade)
    mask = Image.new("L", art.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, *art.size), c.s(26), fill=255)
    c.im.paste(art, c.s((x0, y0)), mask)
    c.d = ImageDraw.Draw(c.im, "RGBA")
    c.rect((x0, y0, x1, y1), 26, outline=(255, 255, 255, 30))

    av = 150
    ax, ay = x0 + 40, y0 + (HEADER - av) // 2
    c.d.ellipse(c.s((ax - 6, ay - 6, ax + av + 6, ay + av + 6)), fill=accent + (255,))
    c.d.ellipse(c.s((ax - 3, ay - 3, ax + av + 3, ay + av + 3)), fill=BG + (255,))
    c.im.alpha_composite(
        circle(info.get("avatar"), av * SCALE, info["display_name"]), c.s((ax, ay))
    )

    tx = ax + av + 36
    name = c.fit(info["display_name"], 44, 700, 700)
    c.text((tx, y0 + 52), name, 44, 700)
    c.text((tx, y0 + 112), f"@{info['username']}  ·  {info['id']}", 18, 500, MUTED)
    line_y = y0 + 148
    if info.get("title"):
        t = c.fit(info["title"], 16, 600, 360)
        tw = c.width(t, 16, 600)
        c.rect(
            (tx, line_y, tx + tw + 28, line_y + 32),
            16,
            fill=accent + (70,),
            outline=accent + (140,),
        )
        c.text((tx + 14, line_y + 16), t, 16, 600, TEXT, "lm")
        line_y += 46
    if info.get("bio"):
        c.text((tx, line_y), c.fit(info["bio"], 17, 400, 760), 17, 400, (210, 214, 224))

    # tab and period, top right
    c.text((x1 - 36, y0 + 50), TABS[tab], 30, 700, TEXT, "ra")
    chip = (
        PERIODS[period]
        if tab not in ("level", "achievements", "history")
        else ("Last 12 months" if tab == "history" else "All time")
    )
    cw = c.width(chip, 16, 600)
    c.rect((x1 - 36 - cw - 28, y0 + 100, x1 - 36, y0 + 134), 17, fill=(255, 255, 255, 22))
    c.text((x1 - 36 - (cw + 28) / 2, y0 + 117), chip, 16, 600, TEXT, "mm")
    if info.get("top_role"):
        role, rgb = info["top_role"]
        rgb = rgb or MUTED
        rw = c.width(role, 16, 600)
        rx = x1 - 36 - rw - 44
        c.rect((rx, y0 + 146, x1 - 36, y0 + 180), 17, fill=rgb + (40,), outline=rgb + (120,))
        c.d.ellipse(c.s((rx + 12, y0 + 157, rx + 24, y0 + 169)), fill=rgb + (255,))
        c.text((rx + 32, y0 + 163), role, 16, 600, TEXT, "lm")


def footer(c: Canvas, info: dict, notes: list[str], y: float) -> float:
    """Footer under content that ended at `y`; returns the image's bottom edge."""
    y += 14
    c.text(
        (PAD + 4, y), "   ·   ".join([f"Updated {info['updated']}"] + notes), 15, 500, FAINT, "ls"
    )
    c.text((W - PAD - 4, y), "Times in UTC", 15, 500, FAINT, "rs")
    return y + PAD - 6


# --- widgets -------------------------------------------------------------------


def tile(c: Canvas, box, label, value, sub=None, sub_fill=MUTED) -> None:
    x0, y0, x1, _ = box
    c.text((x0 + 22, y0 + 22), label.upper(), 13, 600, MUTED)
    c.text((x0 + 22, y0 + 46), c.fit(value, 32, 700, x1 - x0 - 44), 32, 700)
    if sub:
        c.text((x0 + 22, y0 + 92), c.fit(sub, 15, 500, x1 - x0 - 44), 15, 500, sub_fill)


def tiles(c: Canvas, y: int, items, height: int = 124) -> int:
    n = len(items)
    w = (W - 2 * PAD - GAP * (n - 1)) / n
    boxes = [(PAD + i * (w + GAP), y, PAD + i * (w + GAP) + w, y + height) for i in range(n)]
    c.cards(boxes)
    for box, item in zip(boxes, items, strict=True):
        tile(c, box, *item)
    return y + height + GAP


def ring(c: Canvas, center, r, frac, width, color, label=None, sub=None) -> None:
    cx, cy = center
    box = (cx - r, cy - r, cx + r, cy + r)
    c.d.ellipse(c.s(box), outline=EMPTY + (255,), width=width * SCALE)
    if frac > 0:
        c.d.arc(c.s(box), -90, -90 + 360 * min(frac, 1), fill=color + (255,), width=width * SCALE)
        # round caps
        for ang in (-90, -90 + 360 * min(frac, 1)):
            a = math.radians(ang)
            px, py = cx + (r - width / 2) * math.cos(a), cy + (r - width / 2) * math.sin(a)
            c.d.ellipse(
                c.s((px - width / 2, py - width / 2, px + width / 2, py + width / 2)),
                fill=color + (255,),
            )
    if label:
        c.text((cx, cy - (12 if sub else 0)), label, int(r * 0.42), 800, TEXT, "mm")
    if sub:
        c.text((cx, cy + r * 0.32), sub, 15, 600, MUTED, "mm")


def bars(c: Canvas, box, values, labels, color, missing=None, fmt=num) -> None:
    """Vertical bars; values[i] None is a "no data" slot, drawn as an empty outline."""
    x0, y0, x1, y1 = box
    top = max([v for v in values if v] or [1])
    n = len(values)
    lab_h = 26
    plot_h = y1 - y0 - lab_h - 22
    for frac in (0.5, 1.0):
        gy = y1 - lab_h - plot_h * frac
        c.d.line(c.s((x0, gy, x1, gy)), fill=(255, 255, 255, 16), width=SCALE)
        if any(values):  # no scale to show for an empty chart
            c.text((x0, gy - 4), fmt(top * frac), 12, 500, FAINT, "ls")
    slot = (x1 - x0) / n
    bw = max(4, min(42, slot * 0.62))
    every = max(1, math.ceil(n / 12))
    for i, v in enumerate(values):
        cx = x0 + slot * (i + 0.5)
        base = y1 - lab_h
        if v is None:
            c.rect((cx - bw / 2, base - 18, cx + bw / 2, base), 4, outline=FAINT + (160,))
        elif v > 0:
            h = max(6, plot_h * v / top)
            c.rect(
                (cx - bw / 2, base - h, cx + bw / 2, base),
                min(8, bw / 2),
                fill=mix(color, shift(color, 0.06, 0.08), i / max(1, n - 1)) + (255,),
            )
        else:
            c.rect((cx - bw / 2, base - 3, cx + bw / 2, base), 2, fill=EMPTY + (255,))
        if i % every == 0 or i == n - 1:
            c.text((cx, y1 - 4), labels[i], 12, 500, MUTED, "ms")


def area(c: Canvas, box, values, labels, color, fmt=num) -> None:
    """Line with a filled area under it; None values are gaps."""
    x0, y0, x1, y1 = box
    pts = [(i, v) for i, v in enumerate(values) if v is not None]
    lab_h = 26
    plot = (x0 + 46, y0 + 8, x1, y1 - lab_h)
    px0, py0, px1, py1 = plot
    real = [v for _, v in pts]
    lo, hi = (min(real), max(real)) if real else (0, 1)
    lo = 0 if lo >= 0 and (hi - lo) > hi * 0.3 else lo
    hi = hi if hi > lo else lo + 1
    for frac in (0, 0.5, 1):
        gy = py1 - (py1 - py0) * frac
        c.d.line(c.s((px0, gy, px1, gy)), fill=(255, 255, 255, 16), width=SCALE)
        c.text((x0, gy), fmt(lo + (hi - lo) * frac), 12, 500, FAINT, "lm")
    n = max(1, len(values) - 1)

    def xy(i, v):
        return px0 + (px1 - px0) * i / n, py1 - (py1 - py0) * (v - lo) / (hi - lo)

    every = max(1, math.ceil(len(values) / 8))
    for i, lab in enumerate(labels):
        if i % every == 0 or i == len(labels) - 1:
            c.text((xy(i, lo)[0], y1 - 2), lab, 12, 500, MUTED, "ms")
    if len(pts) < 2:
        if pts:
            x, y = xy(*pts[0])
            c.d.ellipse(c.s((x - 6, y - 6, x + 6, y + 6)), fill=color + (255,))
        return
    line = [xy(i, v) for i, v in pts]
    fill = Image.new("RGBA", c.im.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(fill)
    fd.polygon([c.s(p) for p in [(line[0][0], py1), *line, (line[-1][0], py1)]], fill=color + (70,))
    grad = Image.new("L", (1, 256))
    for i in range(256):
        grad.putpixel((0, i), 255 - i)
    alpha = Image.new("L", c.im.size, 0)
    gy0, gy1 = int(c.s(py0)), int(c.s(py1))
    alpha.paste(grad.resize((c.im.size[0], max(1, gy1 - gy0))), (0, gy0))
    fill.putalpha(Image.composite(fill.getchannel("A"), Image.new("L", c.im.size, 0), alpha))
    c.im.alpha_composite(fill)
    c.d = ImageDraw.Draw(c.im, "RGBA")
    c.d.line([c.s(p) for p in line], fill=color + (255,), width=4 * SCALE, joint="curve")
    x, y = line[-1]
    c.d.ellipse(
        c.s((x - 7, y - 7, x + 7, y + 7)), fill=color + (255,), outline=BG + (255,), width=3 * SCALE
    )


def donut(c: Canvas, box, parts, colors, fmt=num, empty="No data yet") -> None:
    """parts: [(label, value)], largest first; legend to the right of the ring."""
    x0, y0, x1, y1 = box
    r = min(110, (y1 - y0) / 2 - 10)
    cx, cy = x0 + r + 10, (y0 + y1) / 2
    total = sum(v for _, v in parts)
    if not total:
        c.d.ellipse(c.s((cx - r, cy - r, cx + r, cy + r)), outline=EMPTY + (255,), width=26 * SCALE)
        c.text((cx, cy), empty, 15, 600, MUTED, "mm")
        return
    ang = -90.0
    for (_, v), col in zip(parts, colors, strict=False):
        sweep = 360 * v / total
        if sweep > 0.5:
            c.d.arc(
                c.s((cx - r, cy - r, cx + r, cy + r)),
                ang + 0.6,
                ang + sweep - 0.6,
                fill=col + (255,),
                width=26 * SCALE,
            )
        ang += sweep
    c.text((cx, cy - 10), fmt(total), 24, 800, TEXT, "mm")
    c.text((cx, cy + 18), "total", 13, 500, MUTED, "mm")
    lx = cx + r + 34
    row = min(34, (y1 - y0) / max(1, len(parts)))
    ly = cy - row * len(parts) / 2
    for i, ((label, v), col) in enumerate(zip(parts, colors, strict=False)):
        yy = ly + i * row + row / 2
        c.rect((lx, yy - 6, lx + 12, yy + 6), 3, fill=col + (255,))
        c.text((lx + 22, yy), c.fit(label, 15, 500, x1 - lx - 120), 15, 500, TEXT, "lm")
        c.text((x1 - 20, yy), f"{100 * v / total:.0f}%", 15, 600, MUTED, "rm")


def hbars(c: Canvas, box, items, color, fmt=num, empty="No data yet") -> None:
    x0, y0, x1, y1 = box
    if not items:
        c.text(((x0 + x1) / 2, (y0 + y1) / 2), empty, 16, 600, MUTED, "mm")
        return
    top = max(v for _, v in items) or 1
    row = (y1 - y0) / max(5, len(items))
    for i, (label, v) in enumerate(items):
        yy = y0 + i * row
        c.text((x0, yy + 4), c.fit(label, 15, 600, (x1 - x0) * 0.7), 15, 600)
        c.text((x1, yy + 4), fmt(v), 15, 600, MUTED, "ra")
        c.rect((x0, yy + 28, x1, yy + 38), 5, fill=EMPTY + (255,))
        c.gradient_rect(
            (x0, yy + 28, x0 + max(10, (x1 - x0) * v / top), yy + 38),
            5,
            color,
            shift(color, 0.08, 0.1),
        )


def hour_heatmap(c: Canvas, box, grid, color, missing: str | None) -> None:
    """7 rows (Mon..Sun) by 24 hours of message counts."""
    x0, y0, x1, y1 = box
    lx = 44
    cw = (x1 - x0 - lx) / 24
    ch = (y1 - y0 - 24) / 7
    top = max(max(r) for r in grid) or 1
    for d in range(7):
        c.text((x0, y0 + d * ch + ch / 2), WEEKDAYS[d], 12, 600, MUTED, "lm")
        for h in range(24):
            v = grid[d][h]
            cx0 = x0 + lx + h * cw
            fill = mix(EMPTY, color, 0.18 + 0.82 * (v / top) ** 0.6) if v else EMPTY
            c.rect(
                (cx0 + 2, y0 + d * ch + 2, cx0 + cw - 2, y0 + (d + 1) * ch - 2),
                4,
                fill=fill + (255,),
            )
    for h in (0, 6, 12, 18, 23):
        c.text((x0 + lx + h * cw + cw / 2, y1), f"{h:02d}", 12, 500, FAINT, "ms")
    if missing:
        c.rect((x0 + lx + 2, y0 + 2, x1 - 2, y1 - 26), 8, fill=BG + (170,))
        c.text(((x0 + lx + x1) / 2, (y0 + y1 - 24) / 2), missing, 16, 600, MUTED, "mm")


def calendar(
    c: Canvas, box, values: dict[date, float], first: date, last: date, since, color
) -> None:
    """GitHub-style year grid: columns are weeks, rows Mon..Sun.
    Days before tracking began are hollow."""
    x0, y0, x1, y1 = box
    start = first - timedelta(days=first.weekday())
    weeks = (last - start).days // 7 + 1
    lx = 40
    cell = min((x1 - x0 - lx) / weeks, (y1 - y0 - 26) / 7)
    top = max(values.values(), default=0) or 1
    for d in (0, 2, 4):
        c.text((x0, y0 + 26 + d * cell + cell / 2), WEEKDAYS[d], 12, 600, MUTED, "lm")
    month = None
    for w in range(weeks):
        for d in range(7):
            day_ = start + timedelta(days=w * 7 + d)
            if day_ < first or day_ > last:
                continue
            bx, by = x0 + lx + w * cell, y0 + 26 + d * cell
            if day_.day <= 7 and d == 0 and day_.month != month:
                month = day_.month
                c.text((bx, y0), day_.strftime("%b"), 12, 600, MUTED)
            v = values.get(day_, 0)
            if since is None or day_ < since:
                c.rect((bx + 2, by + 2, bx + cell - 2, by + cell - 2), 3, outline=EMPTY + (255,))
            else:
                fill = mix(EMPTY, color, 0.2 + 0.8 * (v / top) ** 0.5) if v else EMPTY
                c.rect((bx + 2, by + 2, bx + cell - 2, by + cell - 2), 3, fill=fill + (255,))


def legend_scale(c: Canvas, x, y, color) -> None:
    c.text((x, y), "Less", 12, 500, MUTED, "rm")
    for i in range(5):
        fill = mix(EMPTY, color, 0.2 + 0.8 * (i / 4) ** 0.5) if i else EMPTY
        c.rect((x + 10 + i * 20, y - 7, x + 24 + i * 20, y + 7), 3, fill=fill + (255,))
    c.text((x + 116, y), "More", 12, 500, MUTED, "lm")
    c.rect((x + 170, y - 7, x + 184, y + 7), 3, outline=EMPTY + (255,))
    c.text((x + 192, y), "No data", 12, 500, MUTED, "lm")


def _places(n: int) -> str:
    return "place" if n == 1 else "places"


def delta(now: int | None, before: int | None) -> tuple[str, tuple]:
    if now is None:
        return "not ranked", MUTED
    if before is None:
        return "new this period", MUTED
    if now < before:
        return f"up {before - now} {_places(before - now)}", GOOD
    if now > before:
        return f"down {now - before} {_places(now - before)}", BAD
    return "no change", MUTED


# --- series helpers ------------------------------------------------------------


def bucketed(series: dict[date, int], start: date | None, now: date, since: date | None):
    """Bars for a period: days up to 31, weeks up to ~13, months beyond.
    A bucket wholly before tracking began is None (no data)."""
    first = start or since or now
    span = (now - first).days + 1
    if span <= 31:
        n = max(span, 7)
        days = [now - timedelta(days=n - 1 - i) for i in range(n)]
        vals = [None if since is None or d < since else series.get(d, 0) for d in days]
        return vals, [d.strftime("%-d %b" if n <= 7 else "%-d") for d in days]
    if span <= 100:
        n = math.ceil(span / 7)
        out, labels = [], []
        for i in range(n):
            end = now - timedelta(days=7 * (n - 1 - i))
            b = [end - timedelta(days=k) for k in range(7)]
            out.append(None if since is None or end < since else sum(series.get(d, 0) for d in b))
            labels.append(end.strftime("%-d %b"))
        return out, labels
    months = []
    y, m = first.year, first.month
    while (y, m) <= (now.year, now.month):
        months.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    months = months[-24:]
    out = []
    for y, m in months:
        last_day = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
        if since is None or last_day < since:
            out.append(None)
        else:
            out.append(sum(v for d, v in series.items() if d.year == y and d.month == m))
    return out, [date(y, m, 1).strftime("%b" if len(months) <= 12 else "%b %y") for y, m in months]


# --- tabs ----------------------------------------------------------------------


def _overview(c, info, raw, sm):
    y = PAD + HEADER + GAP
    m, v, lv = sm["messages"], sm["voice"], sm["level"]
    xr = raw["xp_rank"] or {}
    rank = f"#{xr['rank']}" if lv["total_xp"] and xr.get("rank") else "—"
    y = tiles(
        c,
        y,
        [
            ("Messages", num(m["period"]), f"{num(m['lifetime'])} lifetime"),
            ("Voice", hours(v["period"]), f"{hours(v['lifetime'])} lifetime"),
            (
                "Server rank",
                rank,
                f"of {num(xr.get('total') or 0)} with XP" if rank != "—" else "No XP yet",
            ),
            ("Streak", f"{sm['streak']['current']}d", f"best {sm['streak']['longest']} days"),
        ],
    )
    left = (PAD, y, PAD + 1000, y + 360)
    right = (PAD + 1000 + GAP, y, W - PAD, y + 360)
    c.cards([left, right])
    c.card_title(left, "Daily activity", "messages")
    vals, labels = bucketed(sm["series"]["messages"], raw["start"], raw["now"], raw["stats_since"])
    bars(c, (left[0] + 24, left[1] + 64, left[2] - 24, left[3] - 18), vals, labels, c.accent)
    cx = (right[0] + right[2]) / 2
    ring(c, (cx, right[1] + 150), 100, lv["fraction"], 18, c.accent, f"{lv['level']}", "LEVEL")
    c.text((cx, right[1] + 284), f"{num(lv['into'])} / {num(lv['need'])} XP", 18, 700, TEXT, "mm")
    c.text(
        (cx, right[1] + 314),
        f"{lv['fraction'] * 100:.0f}% to level {lv['level'] + 1}",
        15,
        500,
        MUTED,
        "mm",
    )
    y += 360 + GAP

    facts = (PAD, y, PAD + 760, y + 230)
    badges = (PAD + 760 + GAP, y, W - PAD, y + 230)
    c.cards([facts, badges])
    c.card_title(facts, "Membership")
    rows = [
        ("Account created", day(info["created"])),
        ("Joined server", day(info["joined"])),
        ("Member for", info["member_for"]),
        ("Busiest day", m["weekday"] or "—"),
    ]
    for i, (k, val) in enumerate(rows):
        yy = facts[1] + 72 + i * 38
        c.text((facts[0] + 24, yy), k, 16, 500, MUTED)
        c.text((facts[2] - 24, yy), val, 16, 600, TEXT, "ra")
    earned = [a for a in sm["achievements"] if a["earned"]]
    c.card_title(badges, "Badges", f"{len(earned)} of {len(sm['achievements'])}")
    if not earned:
        c.text(
            ((badges[0] + badges[2]) / 2, badges[1] + 130),
            "No badges yet: see the Achievements tab",
            16,
            500,
            MUTED,
            "mm",
        )
    for i, a in enumerate(earned[-6:]):
        badge(c, (badges[0] + 24 + i * 120, badges[1] + 66), a, c.accent)
    return y + 230 + GAP


def badge(c, xy, a, color, size=100):
    x, y = xy
    r = 34
    cx, cy = x + size / 2, y + r + 4
    col = (255, 196, 0) if a["rare"] else color
    if a["earned"]:
        c.d.ellipse(
            c.s((cx - r, cy - r, cx + r, cy + r)),
            fill=mix(BG, col, 0.35) + (255,),
            outline=col + (255,),
            width=3 * SCALE,
        )
    else:
        c.d.ellipse(c.s((cx - r, cy - r, cx + r, cy + r)), fill=EMPTY + (255,))
    c.text(
        (cx, cy),
        a["label"],
        18 if len(a["label"]) > 3 else 20,
        800,
        TEXT if a["earned"] else FAINT,
        "mm",
    )
    c.text(
        (cx, cy + r + 22),
        c.fit(a["name"], 13, 600, size + 10),
        13,
        600,
        TEXT if a["earned"] else MUTED,
        "mm",
    )


def _channels(items):
    """Top five plus everything else as "Other"."""
    top, rest = items[:5], items[5:]
    if rest:
        top = top + [("Other", sum(v for _, v in rest))]
    return top


def _text(c, info, raw, sm):
    y = PAD + HEADER + GAP
    m = sm["messages"]
    y = tiles(
        c,
        y,
        [
            ("Lifetime", num(m["lifetime"]), None),
            ("Today", num(m["today"]), None),
            ("Last 7 days", num(m["week"]), None),
            ("Last 30 days", num(m["month"]), None),
            ("Per day", num(m["per_day"]), "in this period"),
            ("Streak", f"{sm['streak']['current']}d", f"best {sm['streak']['longest']}"),
        ],
        height=116,
    )
    chart = (PAD, y, PAD + 940, y + 330)
    dn = (PAD + 940 + GAP, y, W - PAD, y + 330)
    c.cards([chart, dn])
    c.card_title(chart, "Messages", f"busiest day: {m['weekday'] or '—'}")
    vals, labels = bucketed(sm["series"]["messages"], raw["start"], raw["now"], raw["stats_since"])
    bars(c, (chart[0] + 24, chart[1] + 64, chart[2] - 24, chart[3] - 18), vals, labels, c.accent)
    c.card_title(dn, "Channels")
    parts = _channels(info["channels"])
    donut(c, (dn[0] + 24, dn[1] + 60, dn[2] - 10, dn[3] - 16), parts, palette(c.accent, len(parts)))
    y += 330 + GAP
    top = (PAD, y, PAD + 560, y + 300)
    heat = (PAD + 560 + GAP, y, W - PAD, y + 300)
    c.cards([top, heat])
    c.card_title(top, "Top channels")
    hbars(c, (top[0] + 24, top[1] + 66, top[2] - 24, top[3] - 16), info["channels"][:5], c.accent)
    c.card_title(heat, "When you're active", "messages by hour")
    grid = [[0] * 24 for _ in range(7)]
    for r in raw["hourly"]:
        grid[r["dow"]][r["hour"]] += r["n"]
    # no hourly rows and tracking began inside this period: say so rather than show zeros
    missing = None
    if not any(map(any, grid)) and (raw["start"] is None or raw["new_since"] > raw["start"]):
        missing = f"Hourly tracking started {day(raw['new_since'])}"
    hour_heatmap(
        c, (heat[0] + 24, heat[1] + 64, heat[2] - 24, heat[3] - 16), grid, c.accent, missing
    )
    return y + 300 + GAP


def _voice(c, info, raw, sm):
    y = PAD + HEADER + GAP
    v = sm["voice"]
    y = tiles(
        c,
        y,
        [
            ("Lifetime", hours(v["lifetime"]), None),
            ("Today", hours(v["today"]), None),
            ("Last 7 days", hours(v["week"]), None),
            ("Last 30 days", hours(v["month"]), None),
            ("Sessions", num(v["sessions"]), "in this period"),
            ("Avg session", hours(v["average"]), f"longest {hours(v['longest'])}"),
        ],
        height=116,
    )
    chart = (PAD, y, PAD + 940, y + 330)
    dn = (PAD + 940 + GAP, y, W - PAD, y + 330)
    c.cards([chart, dn])
    c.card_title(chart, "Voice time", "hours")
    vals, labels = bucketed(sm["series"]["voice"], raw["start"], raw["now"], raw["stats_since"])
    area(
        c,
        (chart[0] + 24, chart[1] + 70, chart[2] - 24, chart[3] - 18),
        [None if x is None else x / 3600 for x in vals],
        labels,
        c.accent,
        fmt=lambda h: f"{h:.0f}h" if h >= 10 else f"{h:.1f}h",
    )
    c.card_title(dn, "Voice channels")
    parts = _channels(info["voice_channels"])
    donut(
        c,
        (dn[0] + 24, dn[1] + 60, dn[2] - 10, dn[3] - 16),
        parts,
        palette(c.accent, len(parts)),
        fmt=hours,
    )
    y += 330 + GAP
    top = (PAD, y, PAD + 760, y + 270)
    split = (PAD + 760 + GAP, y, W - PAD, y + 270)
    c.cards([top, split])
    c.card_title(top, "Most visited")
    hbars(
        c,
        (top[0] + 24, top[1] + 66, top[2] - 24, top[3] - 16),
        info["voice_channels"][:5],
        c.accent,
        fmt=hours,
    )
    c.card_title(split, "How you spend it", "this period")
    total = v["period"] or 0
    afk = min(v["afk"], total)
    rows = [
        ("Active", total - afk, GOOD),
        ("AFK channel", afk, MUTED),
        ("Muted", v["muted"], c.accent),
        ("Deafened", v["deafened"], shift(c.accent, 0.1)),
    ]
    for i, (k, secs, col) in enumerate(rows):
        yy = split[1] + 70 + i * 48
        c.text((split[0] + 24, yy), k, 16, 600)
        c.text(
            (split[2] - 24, yy),
            f"{hours(secs)}  ·  {100 * secs / total:.0f}%" if total else "—",
            15,
            600,
            MUTED,
            "ra",
        )
        c.rect((split[0] + 24, yy + 26, split[2] - 24, yy + 34), 4, fill=EMPTY + (255,))
        if total and secs:
            c.rect(
                (
                    split[0] + 24,
                    yy + 26,
                    split[0] + 24 + (split[2] - split[0] - 48) * min(1, secs / total),
                    yy + 34,
                ),
                4,
                fill=col + (255,),
            )
    return y + 270 + GAP


def _level(c, info, raw, sm):
    y = PAD + HEADER + GAP
    lv = sm["level"]
    xr = raw["xp_rank"] or {}
    big = (PAD, y, PAD + 520, y + 420)
    side = (PAD + 520 + GAP, y, W - PAD, y + 420)
    c.cards([big, side])
    cx = (big[0] + big[2]) / 2
    ring(c, (cx, big[1] + 190), 150, lv["fraction"], 26, c.accent, f"{lv['level']}", "LEVEL")
    c.text(
        (cx, big[1] + 380),
        f"{lv['fraction'] * 100:.1f}% to level {lv['level'] + 1}",
        18,
        600,
        MUTED,
        "mm",
    )
    sx = side[0] + 32
    c.text((sx, side[1] + 30), "Progress", 20, 600)
    c.text(
        (side[2] - 32, side[1] + 32),
        f"{num(lv['into'])} / {num(lv['need'])} XP",
        18,
        700,
        TEXT,
        "ra",
    )
    c.rect((sx, side[1] + 76, side[2] - 32, side[1] + 104), 14, fill=EMPTY + (255,))
    c.gradient_rect(
        (sx, side[1] + 76, sx + max(28, (side[2] - 32 - sx) * lv["fraction"]), side[1] + 104),
        14,
        c.accent,
        shift(c.accent, 0.1, 0.1),
    )
    stats = [
        ("Total XP", num(lv["total_xp"])),
        ("XP to next level", num(lv["need"] - lv["into"])),
        (
            "Server rank",
            f"#{xr['rank']} of {num(xr.get('total') or 0)}"
            if lv["total_xp"] and xr.get("rank")
            else "—",
        ),
        (
            "Messages to level up",
            f"about {num(lv['messages_left'])}"
            if lv["messages_left"] is not None
            else "leveling is off",
        ),
    ]
    for i, (k, val) in enumerate(stats):
        col, row = i % 2, i // 2
        bx = sx + col * ((side[2] - side[0]) / 2 - 16)
        by = side[1] + 140 + row * 96
        c.text((bx, by), k.upper(), 13, 600, MUTED)
        c.text((bx, by + 24), val, 28, 700)
    nr = info.get("next_role")
    c.d.line(
        c.s((sx, side[1] + 334, side[2] - 32, side[1] + 334)), fill=(255, 255, 255, 22), width=SCALE
    )
    if nr:
        name, rgb, need_level = nr
        c.text((sx, side[1] + 352), "NEXT ROLE", 13, 600, MUTED)
        c.d.ellipse(
            c.s((sx, side[1] + 380, sx + 16, side[1] + 396)), fill=(rgb or c.accent) + (255,)
        )
        c.text((sx + 26, side[1] + 388), c.fit(name, 20, 700, 520), 20, 700, TEXT, "lm")
        c.text(
            (side[2] - 32, side[1] + 388), f"unlocks at level {need_level}", 16, 500, MUTED, "rm"
        )
    else:
        c.text((sx, side[1] + 375), "No more level roles to unlock", 16, 500, MUTED)
    y += 420 + GAP
    chart = (PAD, y, W - PAD, y + 320)
    c.cards([chart])
    c.card_title(chart, "XP over time", f"since {day(raw['new_since'])}")
    hist = raw["history"]
    if len(hist) < 2:
        c.text(
            ((chart[0] + chart[2]) / 2, (chart[1] + chart[3]) / 2 + 10),
            "XP history is recorded daily from "
            + day(raw["new_since"])
            + ". Check back in a few days.",
            17,
            500,
            MUTED,
            "mm",
        )
    else:
        area(
            c,
            (chart[0] + 24, chart[1] + 70, chart[2] - 24, chart[3] - 18),
            [h["total_xp"] for h in hist],
            [h["date"].strftime("%-d %b") for h in hist],
            c.accent,
        )
    return y + 320 + GAP


def _achievements(c, info, raw, sm):
    y = PAD + HEADER + GAP
    items = sm["achievements"]
    cols = 5
    w = (W - 2 * PAD - GAP * (cols - 1)) / cols
    h = 210
    boxes = []
    for i in range(len(items)):
        r, col = divmod(i, cols)
        boxes.append(
            (
                PAD + col * (w + GAP),
                y + r * (h + GAP),
                PAD + col * (w + GAP) + w,
                y + r * (h + GAP) + h,
            )
        )
    c.cards(boxes)
    for box, a in zip(boxes, items, strict=True):
        badge(c, (box[0] + (box[2] - box[0]) / 2 - 50, box[1] + 18), a, c.accent)
        c.text(
            ((box[0] + box[2]) / 2, box[1] + 138),
            c.fit(a["detail"], 13, 500, w - 30),
            13,
            500,
            MUTED,
            "mm",
        )
        if a["earned"]:
            tag = "RARE" if a["rare"] else "EARNED"
            col = (255, 196, 0) if a["rare"] else GOOD
            c.text(((box[0] + box[2]) / 2, box[1] + 170), tag, 13, 800, col, "mm")
        else:
            c.rect((box[0] + 24, box[1] + 162, box[2] - 24, box[1] + 170), 4, fill=EMPTY + (255,))
            c.rect(
                (box[0] + 24, box[1] + 162, box[0] + 24 + (w - 48) * a["progress"], box[1] + 170),
                4,
                fill=c.accent + (255,),
            )
        if a["share"] is not None:
            c.text(
                ((box[0] + box[2]) / 2, box[1] + 192),
                f"{a['share'] * 100:.1f}% of members",
                12,
                500,
                FAINT,
                "mm",
            )
    rows = math.ceil(len(items) / cols)
    return y + rows * (h + GAP)


def _rankings(c, info, raw, sm):
    y = PAD + HEADER + GAP
    rk = raw["ranks"]
    xr = raw["xp_rank"] or {}
    lv = sm["level"]

    def r(v):
        return f"#{v}" if v else "—"

    def above(rank, total):
        pa = percent_above(rank, total)
        return "not ranked yet" if pa is None else f"ahead of {pa * 100:.0f}% of members"

    p = rk["period"]
    y = tiles(
        c,
        y,
        [
            (
                "Overall (XP)",
                r(xr.get("rank") if lv["total_xp"] else None),
                above(xr.get("rank") if lv["total_xp"] else None, xr.get("total") or 0),
            ),
            ("Text", r(p.get("text_rank")), above(p.get("text_rank"), p.get("text_total") or 0)),
            (
                "Voice",
                r(p.get("voice_rank")),
                above(p.get("voice_rank"), p.get("voice_total") or 0),
            ),
        ],
        height=130,
    )
    box = (PAD, y, W - PAD, y + 300)
    c.cards([box])
    c.card_title(box, "Weekly and monthly", "compared with the period before")
    cols = [
        ("This week · text", rk["week"].get("text_rank"), rk["prev_week"].get("text_rank")),
        ("This week · voice", rk["week"].get("voice_rank"), rk["prev_week"].get("voice_rank")),
        ("This month · text", rk["month"].get("text_rank"), rk["prev_month"].get("text_rank")),
        ("This month · voice", rk["month"].get("voice_rank"), rk["prev_month"].get("voice_rank")),
    ]
    cw = (box[2] - box[0] - 48) / 4
    for i, (k, now, before) in enumerate(cols):
        x = box[0] + 24 + i * cw
        c.text((x, box[1] + 90), k.upper(), 13, 600, MUTED)
        c.text((x, box[1] + 118), r(now), 48, 800)
        txt, col = delta(now, before)
        c.text((x, box[1] + 196), txt, 16, 600, col)
        c.text((x, box[1] + 226), f"was {r(before)}", 14, 500, FAINT)
    return y + 300 + GAP


def _history(c, info, raw, sm):
    y = PAD + HEADER + GAP
    now = raw["now"]
    first = now - timedelta(days=364)
    combined: dict[date, float] = {}
    for d, n in sm["series"]["messages"].items():
        combined[d] = combined.get(d, 0) + n
    for d, s in sm["series"]["voice"].items():
        combined[d] = combined.get(d, 0) + s / 300  # five voice minutes count as a message
    box = (PAD, y, W - PAD, y + 330)
    c.cards([box])
    active = sum(1 for d, v in combined.items() if v and d >= first)
    c.card_title(box, "Activity calendar", f"active on {active} of the last 365 days")
    calendar(
        c,
        (box[0] + 24, box[1] + 62, box[2] - 24, box[3] - 44),
        combined,
        first,
        now,
        raw["stats_since"],
        c.accent,
    )
    legend_scale(c, box[2] - 260, box[3] - 24, c.accent)
    c.text(
        (box[0] + 24, box[3] - 24),
        f"Messages plus voice · tracked since {day(raw['stats_since'])}",
        13,
        500,
        FAINT,
        "lm",
    )
    y += 330 + GAP
    s = sm["streak"]
    y = tiles(
        c,
        y,
        [
            ("Current streak", f"{s['current']} days", None),
            ("Longest streak", f"{s['longest']} days", None),
            ("Active days", num(len([d for d, v in combined.items() if v])), "all time"),
            ("First seen", day(min(combined) if combined else None), None),
        ],
        height=116,
    )
    return y


DRAW = {
    "overview": _overview,
    "text": _text,
    "voice": _voice,
    "level": _level,
    "achievements": _achievements,
    "rankings": _rankings,
    "history": _history,
}


def dashboard(info: dict, raw: dict, sm: dict, tab: str) -> bytes:
    accent = info.get("accent") or accent_from(info.get("avatar"))
    c = Canvas(accent)
    header(c, info, tab, raw["period"])
    end = DRAW[tab](c, info, raw, sm)
    notes = []
    if raw["stats_since"]:
        notes.append(f"Stats tracked since {day(raw['stats_since'])}")
    return c.finish(footer(c, info, notes, end))


def notice(info: dict, title: str, body: str) -> bytes:
    """A small card for "not tracked" and similar states."""
    accent = info.get("accent") or accent_from(info.get("avatar"))
    c = Canvas(accent)
    header(c, info, "overview", "all")
    box = (PAD, PAD + HEADER + GAP, W - PAD, PAD + HEADER + 220)
    c.cards([box])
    c.text((W / 2, box[1] + 70), title, 26, 700, TEXT, "mm")
    c.text((W / 2, box[1] + 118), body, 17, 500, MUTED, "mm")
    return c.finish(box[3] + PAD)


def compare(a: dict, b: dict, rows: list[tuple[str, float, float, callable]]) -> bytes:
    """Two members side by side: avatars on top, one bar pair per statistic."""
    accent_a = a.get("accent") or accent_from(a.get("avatar"))
    accent_b = b.get("accent") or accent_from(b.get("avatar"))
    if accent_a == accent_b:
        accent_b = shift(accent_b, 0.45)
    height = PAD * 2 + 210 + GAP + 70 + len(rows) * 86 + 40
    c = Canvas(accent_a, height)
    half = (W - 2 * PAD - GAP) / 2
    for i, (who, col) in enumerate(((a, accent_a), (b, accent_b))):
        box = (PAD + i * (half + GAP), PAD, PAD + i * (half + GAP) + half, PAD + 210)
        c.cards([box])
        av = 120
        ax, ay = int(box[0] + 32), int(box[1] + 45)
        c.d.ellipse(c.s((ax - 5, ay - 5, ax + av + 5, ay + av + 5)), fill=col + (255,))
        c.im.alpha_composite(
            circle(who.get("avatar"), av * SCALE, who["display_name"]), c.s((ax, ay))
        )
        c.text(
            (ax + av + 28, ay + 30), c.fit(who["display_name"], 34, 700, half - av - 110), 34, 700
        )
        c.text((ax + av + 28, ay + 82), f"@{who['username']}", 17, 500, MUTED)
    box = (PAD, PAD + 210 + GAP, W - PAD, height - PAD)
    c.cards([box])
    c.card_title(box, "Head to head", a.get("period_label", ""))
    mid = W / 2
    for i, (label, va, vb, fmt) in enumerate(rows):
        yy = box[1] + 80 + i * 86
        c.text((mid, yy), label.upper(), 13, 600, MUTED, "mm")
        top = max(va, vb) or 1
        span = half - 140
        c.rect((mid - 40 - span, yy + 22, mid - 40, yy + 40), 9, fill=EMPTY + (255,))
        c.rect((mid + 40, yy + 22, mid + 40 + span, yy + 40), 9, fill=EMPTY + (255,))
        if va:
            c.rect(
                (mid - 40 - span * va / top, yy + 22, mid - 40, yy + 40), 9, fill=accent_a + (255,)
            )
        if vb:
            c.rect(
                (mid + 40, yy + 22, mid + 40 + span * vb / top, yy + 40), 9, fill=accent_b + (255,)
            )
        wa, wb = va > vb, vb > va
        c.text(
            (mid - 60 - span, yy + 31), fmt(va), 20, 800 if wa else 600, TEXT if wa else MUTED, "rm"
        )
        c.text(
            (mid + 60 + span, yy + 31), fmt(vb), 20, 800 if wb else 600, TEXT if wb else MUTED, "lm"
        )
    return c.finish(height)
