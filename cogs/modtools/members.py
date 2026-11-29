# Copied from slug (https://github.com/slug-discord/slug) extensions/events/member/member.py,
# MIT License, Copyright (c) 2026 slug. Alfred: roles are saved in Postgres instead of
# Redis; slug's beta-tester grant (its own support server) and level-reward restore
# (Phase 5) are not included.
from __future__ import annotations

from bot.slug.compat import *


class MemberEventsMixin(MixinMeta):
    @Cog.listener("on_member_remove")
    async def save_roles_for_restore(self, member: Member) -> None:
        if member.bot:
            return
        role_ids = [r.id for r in member.roles if r.is_assignable()]
        if role_ids:
            await self.bot.db.execute(
                """INSERT INTO role_restore (guild_id, user_id, roles) VALUES ($1, $2, $3)
                   ON CONFLICT (guild_id, user_id) DO UPDATE SET roles = $3, saved_at = now()""",
                member.guild.id,
                member.id,
                role_ids,
            )

    @Cog.listener("on_member_update")
    async def forcenick_event(self, before: Member, after: Member) -> None:
        nickname = await self.bot.db.fetchval(
            "SELECT nickname FROM public.forcenick WHERE guild_id = $1 AND user_id = $2",
            before.guild.id,
            before.id,
        )
        if not nickname or nickname == after.display_name:
            return
        # Someone keeps changing it back: stop fighting and drop the forced nickname.
        if await self.bot.ratelimiter.is_rate_limited(
            f"nick:{after.guild.id}:{after.id}", limit=8, window=15
        ):
            await self.bot.db.execute(
                "DELETE FROM public.forcenick WHERE guild_id = $1 AND user_id = $2",
                before.guild.id,
                before.id,
            )
            return
        with suppress(HTTPException):
            await after.edit(nick=nickname, reason="Forced nickname")
