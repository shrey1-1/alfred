# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
from typing import Optional, TYPE_CHECKING

import discord

from bot.slug.variables import resolve_variables
from bot.slug.parser.embeds import resolve_embed_references
from cogs.setup.modules.tag.models import TagConfig

if TYPE_CHECKING:
    from bot.slug.compat import Slug


async def get_config(
    bot: "Slug",
    guild_id: int,
) -> Optional[TagConfig]:
    row = await bot.db.fetchrow(
        "SELECT * FROM public.tag_config WHERE guild_id = $1",
        guild_id,
    )
    return TagConfig.from_record(row) if row else None


def is_repping(
    member: discord.Member,
) -> bool:
    primary = getattr(member, "primary_guild", None)
    if primary is None:
        return False
    if not getattr(primary, "identity_enabled", False):
        return False
    return primary.id == member.guild.id


async def _send_to(
    bot: "Slug",
    channel_id: Optional[int],
    text: str,
    member: discord.Member,
    **kwargs,
) -> None:
    if not channel_id:
        return
    ch = bot.get_channel(channel_id)
    if isinstance(ch, discord.TextChannel):
        try:
            text = await resolve_embed_references(bot, member.guild.id, text)
            rendered = resolve_variables(text, user=member, guild=member.guild, **kwargs)
            if "{embed}" in rendered or "{container" in rendered or "{content" in rendered:
                from bot.slug.parser.parser import EmbedParser

                parser = EmbedParser()
                parsed = parser.parse(rendered)
                if parsed.embeds or parsed.content:
                    await ch.send(
                        content=parsed.content,
                        embeds=parsed.embeds or None,
                        view=parsed.layout_view or parsed.view,
                    )
                    return
            await ch.send(rendered)
        except discord.HTTPException:
            pass


async def award_tag(
    bot: "Slug",
    member: discord.Member,
    config: TagConfig,
) -> None:
    rewards = await bot.db.fetch(
        "SELECT role_id FROM public.tag_rewards WHERE guild_id = $1",
        member.guild.id,
    )
    for row in rewards:
        role = member.guild.get_role(row["role_id"])
        if (
            role
            and role not in member.roles
            and role.is_assignable()
            and not role.permissions.administrator
        ):
            try:
                await member.add_roles(role, reason="Tag reward")
            except discord.HTTPException:
                pass

    await bot.db.execute(
        "INSERT INTO public.tag_members (guild_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
        member.guild.id,
        member.id,
    )

    tag_count = sum(
        1
        for m in member.guild.members
        if getattr(m, "primary_guild", None) is not None
        and getattr(m.primary_guild, "identity_enabled", False)
        and getattr(m.primary_guild, "id", None) == member.guild.id
    )

    if config.message_enabled:
        ch_id = config.message_channel_id or config.channel_id
        await _send_to(
            bot,
            ch_id,
            config.message or "thank you {user} for representing our tag on your profile",
            member,
            tags=tag_count,
        )


async def revoke_tag(
    bot: "Slug",
    member: discord.Member,
    config: TagConfig,
) -> None:
    rewards = await bot.db.fetch(
        "SELECT role_id FROM public.tag_rewards WHERE guild_id = $1",
        member.guild.id,
    )
    for row in rewards:
        role = member.guild.get_role(row["role_id"])
        if role and role in member.roles:
            try:
                await member.remove_roles(role, reason="Tag revoked")
            except discord.HTTPException:
                pass

    await bot.db.execute(
        "DELETE FROM public.tag_members WHERE guild_id = $1 AND user_id = $2",
        member.guild.id,
        member.id,
    )

    tag_count = sum(
        1
        for m in member.guild.members
        if getattr(m, "primary_guild", None) is not None
        and getattr(m.primary_guild, "identity_enabled", False)
        and getattr(m.primary_guild, "id", None) == member.guild.id
    )

    if config.revoke_enabled and config.revoke_message:
        ch_id = config.revoke_channel_id or config.channel_id
        await _send_to(bot, ch_id, config.revoke_message, member, tags=tag_count)


_SYNC_CONCURRENCY = 2
_SYNC_DELAY = 0.3


async def sync_tag_rewards(
    bot: "Slug",
    guild: discord.Guild,
    roles: Optional[list[discord.Role]] = None,
) -> dict[str, int]:
    stats = {"scanned": 0, "granted": 0, "failed": 0, "skipped": 0}

    if roles is None:
        rows = await bot.db.fetch(
            "SELECT role_id FROM public.tag_rewards WHERE guild_id = $1",
            guild.id,
        )
        roles = [guild.get_role(row["role_id"]) for row in rows]

    roles = [
        role
        for role in roles
        if role is not None and role.is_assignable() and not role.permissions.administrator
    ]
    if not roles:
        return stats

    if guild.chunked:
        members = list(guild.members)
    else:
        try:
            members = await guild.chunk(cache=False)
        except discord.HTTPException:
            members = list(guild.members)

    ignored_users = {
        row["user_id"]
        for row in await bot.db.fetch(
            "SELECT user_id FROM public.tag_ignore WHERE guild_id = $1",
            guild.id,
        )
    }
    ignored_roles = {
        row["role_id"]
        for row in await bot.db.fetch(
            "SELECT role_id FROM public.tag_ignore_roles WHERE guild_id = $1",
            guild.id,
        )
    }

    targets: list[tuple[discord.Member, list[discord.Role]]] = []
    for member in members:
        stats["scanned"] += 1
        if member.bot or not is_repping(member):
            continue
        if member.id in ignored_users:
            continue
        if ignored_roles.intersection(role.id for role in member.roles):
            continue
        missing = [role for role in roles if role not in member.roles]
        if not missing:
            stats["skipped"] += 1
            continue
        targets.append((member, missing))

    if not targets:
        return stats

    sem = asyncio.Semaphore(_SYNC_CONCURRENCY)

    async def _apply(
        member: discord.Member,
        missing: list[discord.Role],
    ) -> None:
        async with sem:
            try:
                await member.add_roles(*missing, reason="Tag reward sync")
                stats["granted"] += 1
            except discord.HTTPException:
                stats["failed"] += 1
            await asyncio.sleep(_SYNC_DELAY)

    await asyncio.gather(*(_apply(member, missing) for member, missing in targets))
    return stats
