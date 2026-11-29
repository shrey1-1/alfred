# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import json
from typing import (
    TYPE_CHECKING,
    Optional,
)

if TYPE_CHECKING:
    from redis.asyncio import Redis


class AntiNukeCache:
    """
    Redis hot-path wrapper for antinuke.
    All methods that run on every audit log entry are pipelined.
    """

    _SEEN_TTL = 3_600  # 1 hour dedup audit log entries
    _WL_TTL = 60  # 1 min whitelist set
    _STAFF_TTL = 60  # 1 min staff role set
    _ADMINS_TTL = 60  # 1 min admin user set

    def __init__(
        self,
        redis: "Redis",
    ) -> None:
        self.redis = redis

    async def is_seen(
        self,
        entry_id: int,
    ) -> bool:
        """Returns True if this audit log entry was already processed."""
        return not await self.redis.set(
            f"an:seen:{entry_id}",
            1,
            ex=self._SEEN_TTL,
            nx=True,
        )

    async def actor_check(
        self,
        guild_id: int,
        actor_id: int,
        actor_role_ids: list[int],
        *,
        db=None,
        module: Optional[str] = None,
    ) -> tuple[bool, bool, bool]:
        """
        Single pipeline round-trip.
        Returns (is_whitelisted, is_punished, is_admin).
        Falls back to DB for whitelist, admins, and staff roles if cache keys are missing.
        Checks both the global whitelist and, when module is given, the per-module whitelist.
        """
        wl_key = f"an:wl:{guild_id}"
        adm_key = f"an:admins:{guild_id}"
        staff_key = f"an:staff:{guild_id}"

        pipe = self.redis.pipeline()
        pipe.exists(wl_key)
        pipe.sismember(wl_key, actor_id)
        pipe.exists(f"an:punished:{guild_id}:{actor_id}")
        pipe.exists(adm_key)
        pipe.sismember(adm_key, actor_id)
        pipe.exists(staff_key)
        for rid in actor_role_ids:
            pipe.sismember(staff_key, rid)
        for rid in actor_role_ids:
            pipe.sismember(wl_key, rid)
        results = await pipe.execute()

        n_roles = len(actor_role_ids)
        wl_key_exists = bool(results[0])
        is_wl = bool(results[1])
        is_punished = bool(results[2])
        adm_key_exists = bool(results[3])
        is_admin = bool(results[4])
        staff_key_exists = bool(results[5])
        staff_hits = results[6 : 6 + n_roles]
        wl_role_hits = results[6 + n_roles : 6 + 2 * n_roles]
        has_staff = any(staff_hits) if actor_role_ids else False
        is_wl = is_wl or (any(wl_role_hits) if actor_role_ids else False)

        if db is not None:
            if not wl_key_exists:
                rows = await db.fetch(
                    "SELECT target_id FROM antinuke.whitelist WHERE guild_id = $1",
                    guild_id,
                )
                ids = [r["target_id"] for r in rows]
                if ids:
                    await self.redis.sadd(wl_key, *ids)
                    await self.redis.expire(wl_key, self._WL_TTL)
                    is_wl = actor_id in ids or bool(set(actor_role_ids) & set(ids))

            if not adm_key_exists:
                rows = await db.fetch(
                    "SELECT user_id FROM antinuke.admins WHERE guild_id = $1",
                    guild_id,
                )
                ids = [r["user_id"] for r in rows]
                if ids:
                    await self.redis.sadd(adm_key, *ids)
                    await self.redis.expire(adm_key, self._ADMINS_TTL)
                    is_admin = actor_id in ids

            if not staff_key_exists and actor_role_ids:
                rows = await db.fetch(
                    "SELECT role_id FROM antinuke.staff_roles WHERE guild_id = $1",
                    guild_id,
                )
                role_ids = [r["role_id"] for r in rows]
                if role_ids:
                    await self.redis.sadd(staff_key, *role_ids)
                    await self.redis.expire(staff_key, self._STAFF_TTL)
                    has_staff = bool(set(actor_role_ids) & set(role_ids))

        globally_bypassed = is_wl or has_staff

        is_module_bypassed = False
        if module and not globally_bypassed:
            mod_wl_key = f"an:wl:{guild_id}:{module}"
            pipe2 = self.redis.pipeline()
            pipe2.exists(mod_wl_key)
            pipe2.sismember(mod_wl_key, actor_id)
            for rid in actor_role_ids:
                pipe2.sismember(mod_wl_key, rid)
            mod_results = await pipe2.execute()

            mod_key_exists = bool(mod_results[0])
            is_mod_wl = bool(mod_results[1])
            has_mod_role = any(mod_results[2:]) if actor_role_ids else False

            if db is not None and not mod_key_exists:
                rows = await db.fetch(
                    "SELECT target_id FROM antinuke.module_whitelist WHERE guild_id = $1 AND module = $2",
                    guild_id,
                    module,
                )
                ids = [r["target_id"] for r in rows]
                if ids:
                    await self.redis.sadd(mod_wl_key, *ids)
                    await self.redis.expire(mod_wl_key, self._WL_TTL)
                    is_mod_wl = actor_id in ids
                    has_mod_role = bool(set(actor_role_ids) & set(ids)) if actor_role_ids else False

            is_module_bypassed = is_mod_wl or has_mod_role

        return globally_bypassed or is_module_bypassed, is_punished, is_admin

    async def increment_threshold(
        self,
        guild_id: int,
        action: str,
        actor_id: int,
        duration_secs: int,
    ) -> int:
        key = f"an:thresh:{guild_id}:{action}:{actor_id}"
        pipe = self.redis.pipeline()
        pipe.incr(key)
        pipe.expire(key, duration_secs, nx=True)
        results = await pipe.execute()
        return int(results[0])

    _PUNISHED_TTL = 30

    async def set_punished(
        self,
        guild_id: int,
        user_id: int,
        roles: list[int],
        ttl: int | None = None,
    ) -> None:
        await self.redis.set(
            f"an:punished:{guild_id}:{user_id}",
            json.dumps(roles),
            ex=ttl if ttl is not None else self._PUNISHED_TTL,
        )

    async def get_punished_roles(
        self,
        guild_id: int,
        user_id: int,
    ) -> list[int]:
        raw = await self.redis.get(f"an:punished:{guild_id}:{user_id}")
        return json.loads(raw) if raw else []

    async def clear_punished(
        self,
        guild_id: int,
        user_id: int,
    ) -> None:
        await self.redis.delete(f"an:punished:{guild_id}:{user_id}")

    async def add_whitelist(
        self,
        guild_id: int,
        target_id: int,
    ) -> None:
        key = f"an:wl:{guild_id}"
        await self.redis.sadd(key, target_id)
        await self.redis.expire(key, self._WL_TTL)

    async def remove_whitelist(
        self,
        guild_id: int,
        target_id: int,
    ) -> None:
        await self.redis.srem(f"an:wl:{guild_id}", target_id)

    async def add_module_whitelist(
        self,
        guild_id: int,
        target_id: int,
        module: str,
    ) -> None:
        key = f"an:wl:{guild_id}:{module}"
        await self.redis.sadd(key, target_id)
        await self.redis.expire(key, self._WL_TTL)

    async def remove_module_whitelist(
        self,
        guild_id: int,
        target_id: int,
        module: str,
    ) -> None:
        await self.redis.srem(f"an:wl:{guild_id}:{module}", target_id)

    async def add_staff(
        self,
        guild_id: int,
        role_id: int,
    ) -> None:
        key = f"an:staff:{guild_id}"
        await self.redis.sadd(key, role_id)
        await self.redis.expire(key, self._STAFF_TTL)

    async def remove_staff(
        self,
        guild_id: int,
        role_id: int,
    ) -> None:
        await self.redis.srem(f"an:staff:{guild_id}", role_id)

    async def add_admin(
        self,
        guild_id: int,
        user_id: int,
    ) -> None:
        key = f"an:admins:{guild_id}"
        await self.redis.sadd(key, user_id)
        await self.redis.expire(key, self._ADMINS_TTL)

    async def remove_admin(
        self,
        guild_id: int,
        user_id: int,
    ) -> None:
        await self.redis.srem(f"an:admins:{guild_id}", user_id)

    async def warm(
        self,
        guild_id: int,
        whitelist_ids: list[int],
        staff_role_ids: list[int],
        admin_user_ids: list[int],
    ) -> None:
        pipe = self.redis.pipeline()
        wl_key = f"an:wl:{guild_id}"
        staff_key = f"an:staff:{guild_id}"
        adm_key = f"an:admins:{guild_id}"

        pipe.delete(wl_key, staff_key, adm_key)
        if whitelist_ids:
            pipe.sadd(wl_key, *whitelist_ids)
            pipe.expire(wl_key, self._WL_TTL)
        if staff_role_ids:
            pipe.sadd(staff_key, *staff_role_ids)
            pipe.expire(staff_key, self._STAFF_TTL)
        if admin_user_ids:
            pipe.sadd(adm_key, *admin_user_ids)
            pipe.expire(adm_key, self._ADMINS_TTL)
        await pipe.execute()

    async def invalidate(
        self,
        guild_id: int,
    ) -> None:
        await self.redis.delete(
            f"an:wl:{guild_id}",
            f"an:staff:{guild_id}",
            f"an:admins:{guild_id}",
        )
        cursor = 0
        pattern = f"an:wl:{guild_id}:*"
        while True:
            cursor, keys = await self.redis.scan(cursor, match=pattern, count=50)
            if keys:
                await self.redis.delete(*keys)
            if cursor == 0:
                break
