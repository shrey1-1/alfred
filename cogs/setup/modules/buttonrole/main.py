# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import logging

from cogs.setup.modules._header import *
from cogs.setup.modules.buttonrole.helpers import (
    generate_code,
    get_button_style,
    parse_emoji,
)
from cogs.setup.modules.buttonrole.views import build_message_view

log = logging.getLogger(__name__)


class ButtonRoleMixin(MixinMeta):
    def _register_br_ipc(self) -> None:
        if not hasattr(self.bot, "ipc") or self.bot.ipc is None:
            return
        self.bot.ipc.add_handler("buttonrole_sync", self._h_br_sync)

    async def _h_br_sync(self, data: dict) -> dict:
        try:
            guild_id = int(data["guild_id"])
            channel_id = int(data["channel_id"])
            message_id = int(data["message_id"])
            channel = self.bot.get_channel(channel_id)
            if channel is None:
                return {"ok": False, "error": "channel not found"}
            message = await channel.fetch_message(message_id)
            view = await build_message_view(self.bot, guild_id, channel_id, message_id)
            await message.edit(view=view)
            self.bot.add_view(view)
            return {"ok": True}
        except Exception as e:
            log.warning("[br-ipc] buttonrole_sync failed: %s", e)
            return {"ok": False, "error": str(e)}

    @group(
        name="buttonrole",
        aliases=["btnr"],
        description="Manage self-assignable roles via buttons.",
        brief="",
        invoke_without_command=True,
    )
    async def buttonrole(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @buttonrole.command(
        name="add",
        description="Add a button role to a message.",
        brief="https://discord.com/channels/.../... Verify @Members green ✅",
    )
    @FakePerms("manage_roles")
    async def buttonrole_add(
        self,
        ctx: Context,
        message: discord.Message,
        label: str,
        role: discord.Role,
        style: str = "primary",
        emoji: Optional[str] = None,
    ) -> None:
        if message.guild != ctx.guild:
            return await ctx.warn(await ctx.tr("config.buttonrole.not_my_message"))
        if message.author.id != ctx.me.id:
            return await ctx.warn(await ctx.tr("config.buttonrole.not_my_message"))
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(await ctx.tr("config.buttonrole.role_too_high"))
        if role.managed:
            return await ctx.warn(await ctx.tr("config.buttonrole.role_managed"))
        if role.permissions.administrator:
            return await ctx.warn(
                f"{role.mention} has the **Administrator** permission, so it can't be a button role."
            )
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )

        if await self.bot.db.fetchval(
            "SELECT 1 FROM public.button_roles WHERE guild_id = $1 AND message_id = $2 AND role_id = $3",
            ctx.guild.id,
            message.id,
            role.id,
        ):
            return await ctx.warn(await ctx.tr("config.buttonrole.role_exists", role=role.mention))

        if await self.bot.db.fetchval(
            "SELECT 1 FROM public.button_roles WHERE guild_id = $1 AND message_id = $2 AND label = $3",
            ctx.guild.id,
            message.id,
            label,
        ):
            return await ctx.warn(await ctx.tr("config.buttonrole.label_exists", label=label))

        total = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.button_roles WHERE guild_id = $1 AND message_id = $2",
                ctx.guild.id,
                message.id,
            )
            or 0
        ) + (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.button_messages WHERE guild_id = $1 AND message_id = $2",
                ctx.guild.id,
                message.id,
            )
            or 0
        )
        if total >= 25:
            return await ctx.warn(await ctx.tr("config.buttonrole.max_buttons"))

        code = generate_code()
        while await self.bot.db.fetchval("SELECT 1 FROM public.button_roles WHERE code = $1", code):
            code = generate_code()

        await self.bot.db.execute(
            """
            INSERT INTO public.button_roles
                (guild_id, channel_id, message_id, label, emoji, role_id, style, code)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            """,
            ctx.guild.id,
            message.channel.id,
            message.id,
            label,
            emoji,
            role.id,
            style.lower(),
            code,
        )

        view = await build_message_view(self.bot, ctx.guild.id, message.channel.id, message.id)
        await message.edit(view=view)
        self.bot.add_view(view)

        await ctx.approve(
            await ctx.tr(
                "config.buttonrole.added",
                style=style,
                label=label,
                role=role.mention,
                jump_url=message.jump_url,
                code=code,
            )
        )

    @buttonrole.command(
        name="remove",
        description="Remove a button role by its code.",
        brief="ABCd1234",
    )
    @FakePerms("manage_roles")
    async def buttonrole_remove(
        self,
        ctx: Context,
        code: str,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT channel_id, message_id FROM public.button_roles WHERE code = $1 AND guild_id = $2",
            code,
            ctx.guild.id,
        )
        if not row:
            return await ctx.warn(await ctx.tr("config.buttonrole.not_found", code=code))

        await self.bot.db.execute(
            "DELETE FROM public.button_roles WHERE code = $1 AND guild_id = $2",
            code,
            ctx.guild.id,
        )

        channel = ctx.guild.get_channel(row["channel_id"])
        if channel:
            try:
                message = await channel.fetch_message(row["message_id"])
                view = await build_message_view(
                    self.bot, ctx.guild.id, row["channel_id"], row["message_id"]
                )
                await message.edit(view=view)
                self.bot.add_view(view)
            except discord.NotFound:
                pass

        await ctx.approve(await ctx.tr("config.buttonrole.removed", code=code))

    @buttonrole.command(
        name="list",
        description="View all button roles in this server.",
        brief="",
    )
    @FakePerms("manage_roles")
    async def buttonrole_list(self, ctx: Context) -> None:
        rows = await self.bot.db.fetch(
            """
            SELECT channel_id, message_id, label, role_id, style, code
            FROM public.button_roles WHERE guild_id = $1 ORDER BY message_id
            """,
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.buttonrole.list_empty"))

        lines = [
            f"`{row['code']}` "
            f"[message](https://discord.com/channels/{ctx.guild.id}/{row['channel_id']}/{row['message_id']}) "
            f"→ `{row['label']}` → <@&{row['role_id']}> (`{row['style']}`)"
            for row in rows
        ]
        title = await ctx.tr("config.buttonrole.list_title")
        embeds = [
            discord.Embed(
                title=title,
                description="\n".join(chunk),
                color=COLORS.NEUTRAL,
            )
            for chunk in discord.utils.as_chunks(lines, 10)
        ]
        await Paginator(ctx, entries=embeds).start()
