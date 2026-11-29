# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import os
from typing import Any, Optional

import aiohttp

from bot.slug.compat import log


_DEFAULT_BASE = (
    os.getenv("SQUALL_URL") or os.getenv("DISCORD_PROXY_URL") or "http://squall:7777"
).rstrip("/")

_TIMEOUT = aiohttp.ClientTimeout(total=10, connect=2)


class Squall:
    _instance: "Squall | None" = None

    def __init__(
        self,
        base_url: str = _DEFAULT_BASE,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._session: Optional[aiohttp.ClientSession] = None

    @classmethod
    def get(cls) -> "Squall":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def bind(
        cls,
        base_url: Optional[str] = None,
    ) -> "Squall":
        # Alfred: bot/squall.py owns Route.BASE (with health checks and fallback).
        return cls(base_url) if base_url else cls.get()

    async def start(self) -> None:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=_TIMEOUT,
                connector=aiohttp.TCPConnector(
                    limit=32,
                    limit_per_host=32,
                    ttl_dns_cache=300,
                ),
                auto_decompress=False,
            )

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Optional[dict] = None,
        priority: str = "normal",
        reason: Optional[str] = None,
    ) -> tuple[int, Any]:
        if self._session is None:
            await self.start()
        assert self._session is not None
        headers: dict[str, str] = {}
        if priority and priority != "normal":
            headers["X-Squall-Priority"] = priority
        if reason:
            headers["X-Audit-Log-Reason"] = reason
        # Alfred: follow whichever base Alfred uses right now (squall, or Discord
        # directly while squall is down; see bot/squall.py), and authenticate
        # ourselves: Alfred's squall holds no default token.
        import discord.http

        base = discord.http.Route.BASE.removesuffix("/api/v10")
        url = f"{base}{path}"
        headers["Authorization"] = f"Bot {os.environ['DISCORD_TOKEN']}"
        async with self._session.request(
            method,
            url,
            json=json,
            headers=headers,
        ) as resp:
            try:
                payload = await resp.json(content_type=None)
            except Exception:
                payload = await resp.text()
            return resp.status, payload

    async def ban(
        self,
        guild_id: int,
        user_id: int,
        *,
        delete_message_seconds: int = 0,
        reason: Optional[str] = None,
        priority: str = "critical",
    ) -> tuple[int, Any]:
        return await self.request(
            "PUT",
            f"/api/v10/guilds/{guild_id}/bans/{user_id}",
            json={"delete_message_seconds": delete_message_seconds},
            priority=priority,
            reason=reason,
        )

    async def kick(
        self,
        guild_id: int,
        user_id: int,
        *,
        reason: Optional[str] = None,
        priority: str = "critical",
    ) -> tuple[int, Any]:
        return await self.request(
            "DELETE",
            f"/api/v10/guilds/{guild_id}/members/{user_id}",
            priority=priority,
            reason=reason,
        )

    async def unban(
        self,
        guild_id: int,
        user_id: int,
        *,
        reason: Optional[str] = None,
        priority: str = "high",
    ) -> tuple[int, Any]:
        return await self.request(
            "DELETE",
            f"/api/v10/guilds/{guild_id}/bans/{user_id}",
            priority=priority,
            reason=reason,
        )

    async def edit_member_roles(
        self,
        guild_id: int,
        user_id: int,
        roles: list[int],
        *,
        reason: Optional[str] = None,
        priority: str = "critical",
    ) -> tuple[int, Any]:
        return await self.request(
            "PATCH",
            f"/api/v10/guilds/{guild_id}/members/{user_id}",
            json={"roles": [str(r) for r in roles]},
            priority=priority,
            reason=reason,
        )

    async def delete_channel(
        self,
        channel_id: int,
        *,
        reason: Optional[str] = None,
        priority: str = "low",
    ) -> tuple[int, Any]:
        return await self.request(
            "DELETE",
            f"/api/v10/channels/{channel_id}",
            priority=priority,
            reason=reason,
        )

    async def delete_role(
        self,
        guild_id: int,
        role_id: int,
        *,
        reason: Optional[str] = None,
        priority: str = "low",
    ) -> tuple[int, Any]:
        return await self.request(
            "DELETE",
            f"/api/v10/guilds/{guild_id}/roles/{role_id}",
            priority=priority,
            reason=reason,
        )

    async def create_channel(
        self,
        guild_id: int,
        payload: dict,
        *,
        reason: Optional[str] = None,
        priority: str = "low",
    ) -> tuple[int, Any]:
        return await self.request(
            "POST",
            f"/api/v10/guilds/{guild_id}/channels",
            json=payload,
            priority=priority,
            reason=reason,
        )

    async def create_role(
        self,
        guild_id: int,
        payload: dict,
        *,
        reason: Optional[str] = None,
        priority: str = "low",
    ) -> tuple[int, Any]:
        return await self.request(
            "POST",
            f"/api/v10/guilds/{guild_id}/roles",
            json=payload,
            priority=priority,
            reason=reason,
        )


def get_client() -> Squall:
    return Squall.get()


async def warmup() -> None:
    await Squall.get().start()
    log.info("squall client ready at %s", Squall.get().base_url)
