"""Route Discord REST calls through squall, falling back to Discord directly.

squall forwards the request path unchanged, so the base must keep /api/v10.
discord.py reads Route.BASE each time it builds a request, so switching it
at runtime takes effect on the next call.
"""

import asyncio
import logging

import aiohttp
import discord.http
import discord.webhook.async_

log = logging.getLogger(__name__)
DIRECT = "https://discord.com/api/v10"
CRITICAL = {"X-Squall-Priority": "critical"}  # pass as headers= on anti-nuke calls


class _DirectRoute(discord.http.Route):
    BASE = DIRECT


def direct_webhooks() -> None:
    """Send webhook and interaction calls straight to Discord.

    Their token is in the URL, not an Authorization header, and squall refuses
    those requests unless it holds a default bot token. Giving squall the token
    would let anything that can reach it act as the bot, so bypass it instead.
    ponytail: patches a discord.py module global; recheck on discord.py upgrades.
    """
    discord.webhook.async_.Route = _DirectRoute


def proxied_base(squall_url: str) -> str:
    return f"{squall_url.rstrip('/')}/api/v10"


def using_squall() -> bool:
    return discord.http.Route.BASE != DIRECT


async def healthy(squall_url: str) -> bool:
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3)) as session:
            async with session.get(f"{squall_url}/healthz") as r:
                return r.status == 200
    except (TimeoutError, aiohttp.ClientError):
        return False


async def check(squall_url: str) -> None:
    """Point at squall if /healthz answers, otherwise at Discord directly."""
    base = proxied_base(squall_url) if await healthy(squall_url) else DIRECT
    if discord.http.Route.BASE != base:
        log.warning("Discord REST base is now %s", base)
        discord.http.Route.BASE = base


async def watch(squall_url: str, interval: float = 15) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await check(squall_url)
        except Exception:
            log.exception("squall health check failed")
