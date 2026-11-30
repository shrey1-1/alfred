# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.application._base import RESUBMIT_MODES, role_grant_problem
from cogs.setup.modules.application.commands import ApplicationCommandsMixin
from cogs.setup.modules.application.views import render_form_message


def _validate_tagscript(code: str) -> bool:
    try:
        EmbedParser().parse(code)
        return True
    except Exception:
        return False


class ApplicationSettingsMixin(ApplicationCommandsMixin):
    @ApplicationCommandsMixin.application.command(
        name="review",
        description="Set the channel where submissions are sent for review.",
        brief="staff #applications",
    )
    @FakePerms("manage_guild")
    async def application_review(
        self,
        ctx: Context,
        name: str,
        channel: discord.TextChannel,
    ) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
        await self.bot.db.execute(
            "UPDATE applications.forms SET review_channel_id = $1 WHERE id = $2",
            channel.id,
            form["id"],
        )
        await ctx.approve(
            await ctx.tr(
                "config.application.settings.review_set",
                name=form["name"],
                channel=channel.mention,
            )
        )

    @ApplicationCommandsMixin.application.command(
        name="role",
        description="Set the role granted to applicants on approval.",
        brief="staff @Member",
    )
    @FakePerms("manage_guild")
    async def application_role(
        self,
        ctx: Context,
        name: str,
        role: discord.Role,
    ) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
        if problem := role_grant_problem(role, ctx.author):
            return await ctx.warn(await ctx.tr(problem, role=role.mention))
        await self.bot.db.execute(
            "UPDATE applications.forms SET role_id = $1 WHERE id = $2",
            role.id,
            form["id"],
        )
        await ctx.approve(
            await ctx.tr(
                "config.application.settings.role_set",
                name=form["name"],
                role=role.mention,
            )
        )

    @ApplicationCommandsMixin.application.command(
        name="log",
        description="Set the channel where approve/reject decisions are logged.",
        brief="staff #application-logs",
    )
    @FakePerms("manage_guild")
    async def application_log(
        self,
        ctx: Context,
        name: str,
        channel: discord.TextChannel,
    ) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
        await self.bot.db.execute(
            "UPDATE applications.forms SET log_channel_id = $1 WHERE id = $2",
            channel.id,
            form["id"],
        )
        await ctx.approve(
            await ctx.tr(
                "config.application.settings.log_set",
                name=form["name"],
                channel=channel.mention,
            )
        )

    @ApplicationCommandsMixin.application.command(
        name="resubmit",
        description="Set how often members can re-apply (unlimited/pending/once).",
        brief="staff pending",
    )
    @FakePerms("manage_guild")
    async def application_resubmit(
        self,
        ctx: Context,
        name: str,
        mode: str,
    ) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
        mode = mode.strip().lower()
        if mode not in RESUBMIT_MODES:
            return await ctx.warn(
                await ctx.tr(
                    "config.application.settings.invalid_mode",
                    modes=", ".join(RESUBMIT_MODES),
                )
            )
        await self.bot.db.execute(
            "UPDATE applications.forms SET resubmit_mode = $1 WHERE id = $2",
            mode,
            form["id"],
        )
        await ctx.approve(
            await ctx.tr(
                "config.application.settings.resubmit_set",
                name=form["name"],
                mode=mode,
            )
        )

    @ApplicationCommandsMixin.application.command(
        name="toggle",
        description="Enable or disable a form (disabled forms can't be applied to).",
        brief="staff",
    )
    @FakePerms("manage_guild")
    async def application_toggle(
        self,
        ctx: Context,
        *,
        name: str,
    ) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
        new_state = not form["enabled"]
        await self.bot.db.execute(
            "UPDATE applications.forms SET enabled = $1 WHERE id = $2",
            new_state,
            form["id"],
        )
        key = (
            "config.application.settings.toggled_on"
            if new_state
            else "config.application.settings.toggled_off"
        )
        await ctx.approve(await ctx.tr(key, name=form["name"]))

    @ApplicationCommandsMixin.application.command(
        name="message",
        aliases=["msg", "embed"],
        description="Set the form's panel message. Plain text or full embed code (like createembed).",
        brief="staff {embed}$v{title: Staff Application}$v{description: Apply below!}",
    )
    @FakePerms("manage_guild")
    async def application_message(
        self,
        ctx: Context,
        name: str,
        *,
        code: str,
    ) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
        if not _validate_tagscript(code):
            return await ctx.warn(await ctx.tr("config.application.settings.invalid_tagscript"))
        await self.bot.db.execute(
            "UPDATE applications.forms SET description = $1 WHERE id = $2",
            code[:4000],
            form["id"],
        )
        await ctx.approve(
            await ctx.tr("config.application.settings.message_set", name=form["name"])
        )

    @ApplicationCommandsMixin.application.group(
        name="option",
        aliases=["opt"],
        description="Customize how a form appears in the apply picker.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def application_option(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @application_option.command(
        name="label",
        description="Set the form's label in the apply picker (supports TagScript variables).",
        brief="staff Staff Application",
    )
    @FakePerms("manage_guild")
    async def application_option_label(
        self,
        ctx: Context,
        name: str,
        *,
        label: str,
    ) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
        await self.bot.db.execute(
            "UPDATE applications.forms SET panel_label = $1 WHERE id = $2",
            label[:100],
            form["id"],
        )
        await ctx.approve(
            await ctx.tr("config.application.settings.option_label_set", name=form["name"])
        )

    @application_option.command(
        name="emoji",
        description="Set the form's emoji in the apply picker. Use 'none' to clear.",
        brief="staff 📝",
    )
    @FakePerms("manage_guild")
    async def application_option_emoji(
        self,
        ctx: Context,
        name: str,
        emoji: str,
    ) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
        value = None
        if emoji.strip().lower() not in ("none", "-", "clear"):
            try:
                value = str(discord.PartialEmoji.from_str(emoji.strip()))
            except Exception:
                return await ctx.warn(await ctx.tr("config.application.settings.invalid_emoji"))
        await self.bot.db.execute(
            "UPDATE applications.forms SET panel_emoji = $1 WHERE id = $2",
            value,
            form["id"],
        )
        key = (
            "config.application.settings.option_emoji_cleared"
            if value is None
            else "config.application.settings.option_emoji_set"
        )
        await ctx.approve(await ctx.tr(key, name=form["name"]))

    @application_option.command(
        name="description",
        aliases=["desc"],
        description="Set the form's sub-text in the apply picker (supports TagScript variables).",
        brief="staff Apply to join the staff team",
    )
    @FakePerms("manage_guild")
    async def application_option_description(
        self,
        ctx: Context,
        name: str,
        *,
        description: str,
    ) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
        await self.bot.db.execute(
            "UPDATE applications.forms SET panel_description = $1 WHERE id = $2",
            description[:100],
            form["id"],
        )
        await ctx.approve(
            await ctx.tr("config.application.settings.option_description_set", name=form["name"])
        )

    @ApplicationCommandsMixin.application.command(
        name="settings",
        aliases=["config", "show"],
        description="Show a form's current configuration and a live preview.",
        brief="staff",
    )
    @FakePerms("manage_guild")
    async def application_settings(
        self,
        ctx: Context,
        *,
        name: str,
    ) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))

        review = (
            ctx.guild.get_channel(form["review_channel_id"]) if form["review_channel_id"] else None
        )
        log = ctx.guild.get_channel(form["log_channel_id"]) if form["log_channel_id"] else None
        role = ctx.guild.get_role(form["role_id"]) if form["role_id"] else None
        fields = await self._app_fields(form["id"])

        dash = "—"
        embed = discord.Embed(
            title=await ctx.tr("config.application.settings.overview_title", name=form["name"]),
            color=COLORS.NEUTRAL,
        )
        embed.add_field(
            name=await ctx.tr("config.application.settings.field_review"),
            value=review.mention if review else dash,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.application.settings.field_role"),
            value=role.mention if role else dash,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.application.settings.field_log"),
            value=log.mention if log else dash,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.application.settings.field_mode"),
            value=f"`{form['resubmit_mode']}`",
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.application.settings.field_enabled"),
            value=str(form["enabled"]),
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.application.settings.field_questions"),
            value=str(len(fields)),
            inline=True,
        )

        preview_content, preview_embeds = render_form_message(
            form,
            guild=ctx.guild,
            member=ctx.author,
            channel=ctx.channel,
        )
        label = await ctx.tr("config.application.settings.preview_label")
        content = f"{label}\n{preview_content}" if preview_content else label
        await ctx.send(
            content=content,
            embeds=[embed, *preview_embeds],
        )
