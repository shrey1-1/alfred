"""Small helpers shared across cogs."""

import re
from datetime import timedelta

from discord.ext import commands

_UNITS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}
_PART = re.compile(
    r"(\d+)\s*(w(?:eeks?)?|d(?:ays?)?|h(?:ours?|rs?)?|m(?:in(?:ute)?s?)?|s(?:ec(?:ond)?s?)?)",
    re.IGNORECASE,
)


def parse_duration(text: str) -> timedelta:
    """'1d', '2h30m', '1 week 2 days' -> timedelta. Raises BadArgument otherwise."""
    text = text.strip()
    parts = _PART.findall(text)
    if not parts or _PART.sub("", text).strip(" ,"):
        raise commands.BadArgument(f"`{text}` isn't a duration. Try `10m`, `2h` or `7d`.")
    return timedelta(seconds=sum(int(n) * _UNITS[unit[0].lower()] for n, unit in parts))


class Duration(commands.Converter[timedelta]):
    """Use as `Duration | None = None` so a non-duration falls through to the next argument."""

    async def convert(self, ctx, argument: str) -> timedelta:
        return parse_duration(argument)


def human_duration(td: timedelta) -> str:
    seconds = int(td.total_seconds())
    out = []
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        if seconds >= size:
            out.append(f"{seconds // size}{unit}")
            seconds %= size
    return " ".join(out) or "0s"
