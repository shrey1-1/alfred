# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import discord

from cogs.setup.modules._header import *
from cogs.setup.modules.tag.helper import (
    award_tag,
    get_config,
    revoke_tag,
)


def _enabled_for(user: discord.User, guild_id: int) -> bool:
    primary = user.primary_guild
    if not getattr(primary, "identity_enabled", False):
        return False
    return primary.id == guild_id


class TagListenerMixin(MixinMeta):
    @Cog.listener()
    async def on_user_update(
        self,
        before: discord.User,
        after: discord.User,
    ) -> None:
        if after.bot:
            return

        for guild in self.bot.guilds:
            had = _enabled_for(before, guild.id)
            has_now = _enabled_for(after, guild.id)
            if had == has_now:
                continue

            member = guild.get_member(after.id)
            if member is None:
                continue

            config = await get_config(self.bot, guild.id)
            if not config or not config.enabled:
                continue

            ignored = await self.bot.db.fetchval(
                "SELECT 1 FROM public.tag_ignore WHERE guild_id = $1 AND user_id = $2",
                guild.id,
                member.id,
            )
            if ignored:
                continue

            ignored_roles = await self.bot.db.fetch(
                "SELECT role_id FROM public.tag_ignore_roles WHERE guild_id = $1",
                guild.id,
            )
            member_role_ids = {r.id for r in member.roles}
            if any(row["role_id"] in member_role_ids for row in ignored_roles):
                continue

            if has_now:
                await award_tag(self.bot, member, config)
            else:
                await revoke_tag(self.bot, member, config)
