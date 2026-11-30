# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin


def _parse_duration_to_secs(s: str) -> int | None:
    """Parse '30m', '2h', '1d', '24h', '0', 'none' to seconds. Returns None to disable."""
    s = s.strip().lower()
    if s in ("0", "none", "off", "disable", "disabled"):
        return None
    total = 0
    for num, unit in re.findall(r"(\d+)\s*([smhd])", s):
        n = int(num)
        if unit == "s":
            total += n
        elif unit == "m":
            total += n * 60
        elif unit == "h":
            total += n * 3600
        elif unit == "d":
            total += n * 86400
    return total if total > 0 else None


async def _get_topic(bot, guild_id: int, name: str):
    """Fetch a topic by guild_id and case-insensitive name."""
    return await bot.db.fetchrow(
        "SELECT * FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
        guild_id,
        name,
    )


class TicketOptionMixin(BaseTicketMixin):
    # ── option (top-level group) ──────────────────────────────────────────────

    @BaseTicketMixin.ticket.group(
        name="option",
        description="Extended option (topic) management.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def ticket_option(self, ctx: Context):
        await ctx.send_help(ctx.command)

    # ── option trainee (subgroup) ─────────────────────────────────────────────

    @ticket_option.group(
        name="trainee",
        description="Manage trainee settings for a topic.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def ticket_option_trainee(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @ticket_option_trainee.command(
        name="add",
        description="Add a trainee role to a topic.",
        brief="Support @Trainee",
    )
    @FakePerms("administrator")
    async def ticket_option_trainee_add(self, ctx: Context, topic: str, role: discord.Role):
        row = await _get_topic(self.bot, ctx.guild.id, topic)
        if not row:
            return await ctx.warn(f"No topic named **{topic}** found.")
        ids = list(row.get("trainee_role_ids") or [])
        if role.id in ids:
            return await ctx.warn(f"{role.mention} is already a trainee role for **{topic}**.")
        ids.append(role.id)
        await self.bot.db.execute(
            "UPDATE tickets.topics SET trainee_role_ids = $1 WHERE id = $2",
            ids,
            row["id"],
        )
        await ctx.approve(f"Added {role.mention} as a trainee role for **{topic}**.")

    @ticket_option_trainee.command(
        name="remove",
        description="Remove a trainee role from a topic.",
        brief="Support @Trainee",
    )
    @FakePerms("administrator")
    async def ticket_option_trainee_remove(self, ctx: Context, topic: str, role: discord.Role):
        row = await _get_topic(self.bot, ctx.guild.id, topic)
        if not row:
            return await ctx.warn(f"No topic named **{topic}** found.")
        ids = [r for r in (row.get("trainee_role_ids") or []) if r != role.id]
        await self.bot.db.execute(
            "UPDATE tickets.topics SET trainee_role_ids = $1 WHERE id = $2",
            ids,
            row["id"],
        )
        await ctx.approve(f"Removed {role.mention} from trainee roles for **{topic}**.")

    @ticket_option_trainee.command(
        name="claim",
        description="Toggle whether trainees can claim tickets in a topic.",
        brief="Support on",
    )
    @FakePerms("administrator")
    async def ticket_option_trainee_claim(self, ctx: Context, topic: str, toggle: str):
        enabled = toggle.lower() in ("on", "enable", "true", "yes")
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET trainees_can_claim = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            enabled,
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        state = "enabled" if enabled else "disabled"
        await ctx.approve(f"Trainee claiming **{state}** for topic **{topic}**.")

    @ticket_option_trainee.command(
        name="close",
        description="Toggle whether trainees can close tickets in a topic.",
        brief="Support on",
    )
    @FakePerms("administrator")
    async def ticket_option_trainee_close(self, ctx: Context, topic: str, toggle: str):
        enabled = toggle.lower() in ("on", "enable", "true", "yes")
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET trainees_can_close = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            enabled,
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        state = "enabled" if enabled else "disabled"
        await ctx.approve(f"Trainee closing **{state}** for topic **{topic}**.")

    @ticket_option_trainee.command(
        name="speak",
        description="Toggle whether trainees can speak in tickets for a topic.",
        brief="Support on",
    )
    @FakePerms("administrator")
    async def ticket_option_trainee_speak(self, ctx: Context, topic: str, toggle: str):
        enabled = toggle.lower() in ("on", "enable", "true", "yes")
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET trainees_can_speak = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            enabled,
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        state = "enabled" if enabled else "disabled"
        await ctx.approve(f"Trainee speaking **{state}** for topic **{topic}**.")

    # ── option required ───────────────────────────────────────────────────────

    @ticket_option.group(
        name="required",
        description="Manage required roles for a topic.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def ticket_option_required(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @ticket_option_required.command(
        name="add",
        description="Add a required role to a topic.",
        brief="Support @Verified",
    )
    @FakePerms("administrator")
    async def ticket_option_required_add(self, ctx: Context, topic: str, role: discord.Role):
        row = await _get_topic(self.bot, ctx.guild.id, topic)
        if not row:
            return await ctx.warn(f"No topic named **{topic}** found.")
        ids = list(row.get("required_role_ids") or [])
        if role.id in ids:
            return await ctx.warn(f"{role.mention} is already a required role for **{topic}**.")
        ids.append(role.id)
        await self.bot.db.execute(
            "UPDATE tickets.topics SET required_role_ids = $1 WHERE id = $2",
            ids,
            row["id"],
        )
        await ctx.approve(f"Added {role.mention} as a required role for **{topic}**.")

    @ticket_option_required.command(
        name="remove",
        description="Remove a required role from a topic.",
        brief="Support @Verified",
    )
    @FakePerms("administrator")
    async def ticket_option_required_remove(self, ctx: Context, topic: str, role: discord.Role):
        row = await _get_topic(self.bot, ctx.guild.id, topic)
        if not row:
            return await ctx.warn(f"No topic named **{topic}** found.")
        ids = [r for r in (row.get("required_role_ids") or []) if r != role.id]
        await self.bot.db.execute(
            "UPDATE tickets.topics SET required_role_ids = $1 WHERE id = $2",
            ids,
            row["id"],
        )
        await ctx.approve(f"Removed {role.mention} from required roles for **{topic}**.")

    @ticket_option_required.command(
        name="all",
        description="Toggle whether all required roles must be present (vs any).",
        brief="Support on",
    )
    @FakePerms("administrator")
    async def ticket_option_required_all(self, ctx: Context, topic: str, toggle: str):
        enabled = toggle.lower() in ("on", "enable", "true", "yes")
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET require_all_roles = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            enabled,
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        mode = "all roles required" if enabled else "any role sufficient"
        await ctx.approve(f"Role requirement mode for **{topic}** set to **{mode}**.")

    # ── simple boolean toggles ────────────────────────────────────────────────

    async def _topic_bool_toggle(
        self, ctx: Context, topic: str, toggle: str, column: str, label: str
    ):
        enabled = toggle.lower() in ("on", "enable", "true", "yes")
        updated = await self.bot.db.execute(
            f"UPDATE tickets.topics SET {column} = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            enabled,
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        state = "enabled" if enabled else "disabled"
        await ctx.approve(f"**{label}** {state} for topic **{topic}**.")

    @ticket_option.command(
        name="creator",
        description="Toggle whether the creator can close their own ticket.",
        brief="Support on",
    )
    @FakePerms("administrator")
    async def ticket_option_creator(self, ctx: Context, topic: str, toggle: str):
        await self._topic_bool_toggle(ctx, topic, toggle, "creator_can_close", "Creator can close")

    @ticket_option.command(
        name="leave",
        description="Toggle auto-close when the ticket creator leaves the server.",
        brief="Support on",
    )
    @FakePerms("administrator")
    async def ticket_option_leave(self, ctx: Context, topic: str, toggle: str):
        await self._topic_bool_toggle(ctx, topic, toggle, "close_on_leave", "Close on leave")

    @ticket_option.command(
        name="keepvisible",
        description="Toggle keeping the creator visible after claim.",
        brief="Support on",
    )
    @FakePerms("administrator")
    async def ticket_option_keepvisible(self, ctx: Context, topic: str, toggle: str):
        await self._topic_bool_toggle(
            ctx, topic, toggle, "keep_creator_visible", "Keep creator visible"
        )

    @ticket_option.command(
        name="staffvisible",
        description="Toggle keeping staff visible when a ticket is claimed.",
        brief="Support on",
    )
    @FakePerms("administrator")
    async def ticket_option_staffvisible(self, ctx: Context, topic: str, toggle: str):
        await self._topic_bool_toggle(
            ctx, topic, toggle, "keep_staff_visible_on_claim", "Staff visible on claim"
        )

    @ticket_option.command(
        name="staffspeak",
        description="Toggle whether staff can speak after someone else claims.",
        brief="Support on",
    )
    @FakePerms("administrator")
    async def ticket_option_staffspeak(self, ctx: Context, topic: str, toggle: str):
        await self._topic_bool_toggle(
            ctx, topic, toggle, "staff_can_speak_on_claim", "Staff speak on claim"
        )

    @ticket_option.command(
        name="takeovers",
        description="Toggle whether claim takeovers are allowed.",
        brief="Support on",
    )
    @FakePerms("administrator")
    async def ticket_option_takeovers(self, ctx: Context, topic: str, toggle: str):
        await self._topic_bool_toggle(
            ctx, topic, toggle, "allow_claim_takeovers", "Claim takeovers"
        )

    # ── disable / enable ──────────────────────────────────────────────────────

    @ticket_option.command(
        name="disable",
        description="Disable a topic so it cannot be selected.",
        brief="Support",
    )
    @FakePerms("administrator")
    async def ticket_option_disable(self, ctx: Context, *, topic: str):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET disabled = TRUE WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        await ctx.approve(f"Topic **{topic}** disabled.")

    @ticket_option.command(
        name="enable",
        description="Re-enable a disabled topic.",
        brief="Support",
    )
    @FakePerms("administrator")
    async def ticket_option_enable(self, ctx: Context, *, topic: str):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET disabled = FALSE WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        await ctx.approve(f"Topic **{topic}** enabled.")

    # ── timer settings ────────────────────────────────────────────────────────

    async def _topic_timer_set(
        self, ctx: Context, topic: str, duration: str, column: str, label: str
    ):
        secs = _parse_duration_to_secs(duration)
        updated = await self.bot.db.execute(
            f"UPDATE tickets.topics SET {column} = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            secs,
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        if secs is None:
            await ctx.approve(f"**{label}** disabled for topic **{topic}**.")
        else:
            await ctx.approve(f"**{label}** set to **{secs}s** for topic **{topic}**.")

    @ticket_option.command(
        name="autoclose",
        description="Set auto-close duration for a topic (e.g. 24h, 0 to disable).",
        brief="Support 24h",
    )
    @FakePerms("administrator")
    async def ticket_option_autoclose(self, ctx: Context, topic: str, duration: str):
        await self._topic_timer_set(ctx, topic, duration, "auto_close_secs", "Auto-close timer")

    @ticket_option.command(
        name="autodelete",
        description="Set auto-delete duration after close for a topic.",
        brief="Support 48h",
    )
    @FakePerms("administrator")
    async def ticket_option_autodelete(self, ctx: Context, topic: str, duration: str):
        await self._topic_timer_set(
            ctx, topic, duration, "auto_delete_after_close_secs", "Auto-delete timer"
        )

    @ticket_option.command(
        name="inactivity",
        description="Set the inactivity reminder duration for a topic.",
        brief="Support 12h",
    )
    @FakePerms("administrator")
    async def ticket_option_inactivity(self, ctx: Context, topic: str, duration: str):
        await self._topic_timer_set(ctx, topic, duration, "inactivity_secs", "Inactivity timer")

    # ── category / naming overrides ───────────────────────────────────────────

    @ticket_option.command(
        name="closecategory",
        description="Set the category tickets move to when closed (per topic).",
        brief="Support Closed Tickets",
    )
    @FakePerms("administrator")
    async def ticket_option_closecategory(
        self, ctx: Context, topic: str, *, category: discord.CategoryChannel
    ):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET close_category_id = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            category.id,
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        await ctx.approve(f"Close category for **{topic}** set to **{category.name}**.")

    @ticket_option.command(
        name="claimrename",
        description="Set the channel rename template when a ticket is claimed.",
        brief="Support claimed-{user}",
    )
    @FakePerms("administrator")
    async def ticket_option_claimrename(self, ctx: Context, topic: str, *, template: str):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET claim_rename_template = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            template,
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        await ctx.approve(f"Claim rename template for **{topic}** set to `{template}`.")

    @ticket_option.command(
        name="closerename",
        description="Set the channel rename template when a ticket is closed.",
        brief="Support closed-{user}",
    )
    @FakePerms("administrator")
    async def ticket_option_closerename(self, ctx: Context, topic: str, *, template: str):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET close_rename_template = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            template,
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        await ctx.approve(f"Close rename template for **{topic}** set to `{template}`.")

    @ticket_option.command(
        name="namingformat",
        description="Override the channel name format for a topic.",
        brief="Support ticket-{user}-{number}",
    )
    @FakePerms("administrator")
    async def ticket_option_namingformat(self, ctx: Context, topic: str, *, format: str):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET channel_name_format_override = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            format,
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        await ctx.approve(f"Channel name format override for **{topic}** set to `{format}`.")
