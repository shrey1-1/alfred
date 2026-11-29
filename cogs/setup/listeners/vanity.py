# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import discord

from cogs.setup.modules._header import *
from cogs.setup.modules.vanity.helper import (
    award_vanity,
    get_config,
    has_vanity_in_status,
    member_has_vanity_record,
    revoke_vanity,
)


def _custom_status(
    member: discord.Member,
) -> Optional[str]:
    for activity in member.activities:
        if isinstance(activity, discord.CustomActivity):
            return (activity.name or "").strip().lower()
    return None


class VanityListenerMixin(MixinMeta):
    @Cog.listener("on_presence_update")
    async def vanity_presence_listener(
        self,
        before: discord.Member,
        after: discord.Member,
    ) -> None:
        if after.bot:
            return

        if _custom_status(before) == _custom_status(after):
            return

        config = await get_config(self.bot, after.guild.id)
        if not config or not config.enabled:
            return

        vanity_code = config.target or after.guild.vanity_url_code
        if not vanity_code:
            return

        ignored = await self.bot.db.fetchval(
            "SELECT 1 FROM public.vanity_ignore WHERE guild_id = $1 AND user_id = $2",
            after.guild.id,
            after.id,
        )
        if ignored:
            return

        ignored_roles = await self.bot.db.fetch(
            "SELECT role_id FROM public.vanity_ignore_roles WHERE guild_id = $1",
            after.guild.id,
        )
        member_role_ids = {r.id for r in after.roles}
        if any(row["role_id"] in member_role_ids for row in ignored_roles):
            return

        had = await member_has_vanity_record(self.bot, after.guild.id, after.id)
        has_now = has_vanity_in_status(after, vanity_code, config.strict)

        if not had and has_now:
            await award_vanity(self.bot, after, config)
        elif had and not has_now:
            await revoke_vanity(self.bot, after, config)
