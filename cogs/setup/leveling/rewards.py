# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Any

import discord

from bot.slug.compat import role_grant_problem


# Reward roles go to members automatically, so a role with moderator or admin power is
# never handed out (slug only refused Administrator); see role_grant_problem.
async def apply_reward_roles(
    db: Any,
    member: discord.Member,
    new_level: int,
    stack: bool,
    table: str = "level.role",
) -> None:
    """Grant (and, when not stacking, prune) level reward roles for a member."""
    all_rewards = await db.fetch(
        f"SELECT role_id, level, sticky FROM {table} WHERE guild_id = $1 ORDER BY level ASC",
        member.guild.id,
    )
    if not all_rewards:
        return

    earned_rewards = [row for row in all_rewards if row["level"] <= new_level]
    if not earned_rewards:
        return

    sticky_earned = [row for row in earned_rewards if row["sticky"]]
    to_add = [
        role
        for row in sticky_earned
        if (role := member.guild.get_role(row["role_id"]))
        and role not in member.roles
        and not role_grant_problem(role, None)
    ]
    for role in to_add:
        with suppress(discord.HTTPException):
            await member.add_roles(role, reason="Level reward (sticky)")
        await asyncio.sleep(0.5)

    if stack:
        to_add = [
            role
            for row in earned_rewards
            if not row["sticky"]
            and (role := member.guild.get_role(row["role_id"]))
            and role not in member.roles
            and not role_grant_problem(role, None)
        ]
        for role in to_add:
            with suppress(discord.HTTPException):
                await member.add_roles(role, reason="Level reward")
            await asyncio.sleep(0.5)
        return

    normal_earned = [row for row in earned_rewards if not row["sticky"]]
    if not normal_earned:
        return

    top_row = normal_earned[-1]
    top_role = member.guild.get_role(top_row["role_id"])
    old_roles = [
        role
        for row in all_rewards
        if row["level"] != top_row["level"]
        and not row["sticky"]
        and (role := member.guild.get_role(row["role_id"]))
        and role in member.roles
    ]
    if old_roles:
        with suppress(discord.HTTPException):
            await member.remove_roles(*old_roles, reason="Level reward (non-stack)")
        await asyncio.sleep(0.3)
    if top_role and top_role not in member.roles and not role_grant_problem(top_role, None):
        with suppress(discord.HTTPException):
            await member.add_roles(top_role, reason=f"Level {new_level} reward")


async def update_top_role(
    db: Any,
    guild: discord.Guild,
    top_role_id: int,
) -> None:
    """Move the configured top-XP role onto the current #1 member."""
    role = guild.get_role(top_role_id)
    if not role:
        return

    top_record = await db.fetchrow(
        "SELECT user_id FROM level.member WHERE guild_id = $1 ORDER BY total_xp DESC LIMIT 1",
        guild.id,
    )
    if not top_record:
        return

    top_member = guild.get_member(top_record["user_id"])

    for holder in list(role.members):
        if holder != top_member:
            with suppress(discord.HTTPException):
                await holder.remove_roles(role, reason="Top XP role transfer")
            await asyncio.sleep(0.3)

    if top_member and role not in top_member.roles and not role_grant_problem(role, None):
        with suppress(discord.HTTPException):
            await top_member.add_roles(role, reason="Top XP member")
