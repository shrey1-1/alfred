# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
import asyncio
from contextlib import suppress
from typing import Any

import discord
from discord import (
    Embed,
    HTTPException,
    RateLimited,
)
from discord.ext.commands import BucketType, Cog, cooldown, group
from discord.utils import format_dt

from bot.errors import UserError
from bot.slug.compat import (
    COLORS,
    EMOJIS,
    Bitrate,
    CompositeMetaClass,
    Context,
    FakePerms,
    Member,
    MixinMeta,
    Paginator,
    Region,
    Role,
    Slug,
)

from .interface import Interface, InterfaceButtons

_VM_STATE_MAP: dict[str, int] = {
    "LOCKED": 0b00000001,
    "UNLOCKED": 0b00000010,
    "GHOSTED": 0b00000100,
    "REVEALED": 0b00001000,
    "PERMITTED": 0b00010000,
    "REJECTED": 0b00100000,
    "CLAIMED": 0b01000000,
    "TRANSFERRED": 0b10000000,
}


async def _build_interface_embed(
    ctx: Context | None,
    bot_avatar: str,
    *,
    guild: discord.Guild | None = None,
) -> Embed:
    embed = Embed(
        color=0x2B2D31,
        title="voicemaster",
        description="manage your voice channel with the buttons below.",
    )
    return embed


async def _build_config_embed(
    ctx: Context,
    channel: discord.VoiceChannel,
    author: discord.Member,
) -> Embed:
    _default_role = ctx.guild.default_role
    _perms = channel.permissions_for(_default_role)
    _is_locked = _perms.connect is False

    _lock_indicator = EMOJIS.CONTEXT.APPROVE if _is_locked else EMOJIS.CONTEXT.WARN

    owner_str = await ctx.tr("cogs.vm.config_embed.owner")
    locked_str = await ctx.tr("cogs.vm.config_embed.locked")
    created_str = await ctx.tr("cogs.vm.config_embed.created")
    bitrate_str = await ctx.tr("cogs.vm.config_embed.bitrate")
    connected_str = await ctx.tr("cogs.vm.config_embed.connected")

    _desc_parts = [
        f"**{owner_str}:** {author} (`{author.id}`)",
        f"**{locked_str}:** {_lock_indicator}",
        f"**{created_str}:** {format_dt(channel.created_at, style='R')}",
        f"**{bitrate_str}:** {int(channel.bitrate / 1000)}kbps",
        f"**{connected_str}:** `{len(channel.members)}`"
        + (f"/`{channel.user_limit}`" if channel.user_limit else ""),
    ]

    return Embed(
        color=COLORS.NEUTRAL,
        title=channel.name,
        description="\n".join(_desc_parts),
    )


async def _db_update_config(
    bot: Slug,
    guild_id: int,
    field: str,
    value: Any,
) -> bool:
    try:
        await bot.db.execute(
            f"""UPDATE voicemaster.configuration SET {field} = $2 WHERE guild_id = $1""",
            guild_id,
            value,
        )
        return True
    except Exception:
        return False


class VoiceMaster(
    MixinMeta,
    Cog,
    metaclass=CompositeMetaClass,
):
    """Temporary voice channels owned by the member who created them."""

    def __init__(self, bot: Slug):
        self.bot: Slug = bot
        self._config_cache: dict[int, Any] = {}

    def _register_vm_ipc(self) -> bool:
        if not hasattr(self.bot, "ipc") or self.bot.ipc is None:
            return False
        self.bot.ipc.add_handler("tempvoice_active", self._h_tempvoice_active)
        self.bot.ipc.add_handler("tempvoice_action", self._h_tempvoice_action)
        self.bot.ipc.add_handler("tempvoice_post_interface", self._h_post_interface)
        self.bot.ipc.add_handler("tempvoice_interface_layout", self._h_interface_layout)
        return True

    async def _h_interface_layout(self, data: dict) -> dict:
        from .interface import interface_action_catalog, interface_default_layout

        return {
            "ok": True,
            "layout": interface_default_layout(self.bot),
            "actions": interface_action_catalog(),
        }

    async def _h_post_interface(self, data: dict) -> dict:
        try:
            guild_id = int(data.get("guild_id") or 0)
            channel_id = int(data.get("channel_id") or 0)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "bad ids"}
        embed_code = (data.get("embed_code") or "").strip() or None
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return {"ok": False, "reason": "guild not on cluster"}
        ch = guild.get_channel(channel_id)
        if not isinstance(ch, discord.TextChannel):
            return {"ok": False, "reason": "channel must be text"}

        try:
            if embed_code:
                from bot.slug.compat import EmbedScript

                script = EmbedScript(embed_code)
                payload = await script.compile(guild=guild)
                content = payload.get("content") if isinstance(payload, dict) else None
                embeds = payload.get("embeds") or (
                    [payload["embed"]] if payload.get("embed") else []
                )
                await ch.send(
                    content=content, embeds=embeds[:10] or None, view=InterfaceButtons(self.bot)
                )
            else:
                await ch.send(view=Interface(self.bot))
        except Exception as e:
            return {"ok": False, "reason": f"send failed: {e}"}
        return {"ok": True}

    _INTERFACE_LAYOUT_VERSION = "3perrow-v1"

    async def cog_load(self) -> None:
        self._register_vm_ipc()

    # Alfred: slug's per-channel commands acted on whatever voice channel the author was
    # in, with no ownership check, so anyone could rename, lock or permit roles into any
    # channel (even staff ones) through the bot. Same rule as the interface buttons
    # (interface.InterfaceChecks): a VoiceMaster channel you own; claim only once the
    # owner has been gone for 60 seconds.
    _OWNER_COMMANDS = frozenset(
        {
            "name",
            "bitrate",
            "limit",
            "lock",
            "unlock",
            "ghost",
            "unghost",
            "permit",
            "reject",
            "transfer",
            "claim",
        }
    )

    async def cog_check(self, ctx: Context) -> bool:
        cmd = ctx.command
        if not (
            cmd.parent and cmd.parent.name == "voicemaster" and cmd.name in self._OWNER_COMMANDS
        ):
            return True
        channel = ctx.author.voice.channel if ctx.author.voice else None
        if not channel:
            raise UserError(await ctx.tr("cogs.vm.configuration.not_in_voice"))
        row = await self.bot.db.fetchrow(
            "SELECT owner_id, owner_left_at FROM voicemaster.channels WHERE channel_id = $1",
            channel.id,
        )
        if not row:
            raise UserError(await ctx.tr("cogs.vm.interface.not_in_vm_channel"))
        if row["owner_id"] == ctx.author.id:
            return True
        if cmd.name != "claim":
            raise UserError(await ctx.tr("cogs.vm.interface.no_ownership"))
        if row["owner_id"] in (m.id for m in channel.members) or not row["owner_left_at"]:
            raise UserError(await ctx.tr("cogs.vm.interface.owner_still_active"))
        remaining = 60 - (discord.utils.utcnow() - row["owner_left_at"]).total_seconds()
        if remaining > 0:
            raise UserError(
                await ctx.tr("cogs.vm.interface.claim_wait", seconds=f"**{int(remaining) + 1}s**")
            )
        return True

    @Cog.listener("on_ready")
    async def _vm_ipc_ready(self) -> None:
        self._register_vm_ipc()
        await asyncio.sleep(2)
        self.bot.add_view(Interface(self.bot))

    async def _refresh_interface(self, guild: discord.Guild) -> bool:
        row = await self.bot.db.fetchrow(
            "SELECT interface_id FROM voicemaster.configuration WHERE guild_id = $1",
            guild.id,
        )
        if not row or not row["interface_id"]:
            return False
        channel = guild.get_channel(row["interface_id"])
        if not isinstance(channel, discord.TextChannel):
            return False
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.read_message_history):
            return False
        target = None
        try:
            async for msg in channel.history(limit=30):
                if msg.author.id == self.bot.user.id and msg.components:
                    target = msg
                    break
        except HTTPException:
            target = None
        try:
            if target:
                try:
                    await target.edit(embed=None, view=Interface(self.bot))
                except HTTPException:
                    if not perms.send_messages:
                        return False
                    await channel.send(view=Interface(self.bot))
                    with suppress(HTTPException):
                        await target.delete()
            elif perms.send_messages:
                await channel.send(view=Interface(self.bot))
            else:
                return False
            return True
        except HTTPException:
            return False

    async def _h_tempvoice_active(self, data: dict) -> dict:
        try:
            guild_id = int(data.get("guild_id") or 0)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "bad guild_id"}
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return {"ok": False, "reason": "guild not on cluster"}
        rows = await self.bot.db.fetch(
            "SELECT channel_id, owner_id FROM voicemaster.channels WHERE guild_id = $1",
            guild_id,
        )
        out: list[dict] = []
        for r in rows:
            ch = guild.get_channel(int(r["channel_id"]))
            if not isinstance(ch, discord.VoiceChannel):
                continue
            owner = guild.get_member(int(r["owner_id"]))
            try:
                locked = ch.overwrites_for(guild.default_role).connect is False
            except Exception:
                locked = False
            out.append(
                {
                    "channel_id": str(ch.id),
                    "name": ch.name,
                    "bitrate": int(ch.bitrate),
                    "user_limit": int(ch.user_limit or 0),
                    "locked": bool(locked),
                    "owner_id": str(r["owner_id"]),
                    "owner_name": owner.display_name if owner else str(r["owner_id"]),
                    "owner_avatar": owner.display_avatar.url if owner else None,
                    "members": [
                        {
                            "id": str(m.id),
                            "name": m.display_name,
                            "avatar_url": m.display_avatar.url,
                            "is_owner": m.id == int(r["owner_id"]),
                        }
                        for m in ch.members
                    ],
                    "member_count": len(ch.members),
                }
            )
        return {"ok": True, "channels": out}

    async def _h_tempvoice_action(self, data: dict) -> dict:
        try:
            guild_id = int(data.get("guild_id") or 0)
            channel_id = int(data.get("channel_id") or 0)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "bad ids"}
        action = str(data.get("action") or "")
        target_id = data.get("target_id")
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return {"ok": False, "reason": "guild not on cluster"}
        ch = guild.get_channel(channel_id)
        if not isinstance(ch, discord.VoiceChannel):
            return {"ok": False, "reason": "channel missing or not voice"}
        try:
            if action == "delete":
                await ch.delete(reason="Dashboard tempvoice delete")
                await self.bot.db.execute(
                    "DELETE FROM voicemaster.channels WHERE channel_id = $1",
                    channel_id,
                )
            elif action == "lock":
                await ch.set_permissions(guild.default_role, connect=False)
            elif action == "unlock":
                await ch.set_permissions(guild.default_role, connect=None)
            elif action == "kick":
                if not target_id:
                    return {"ok": False, "reason": "target_id required"}
                member = guild.get_member(int(target_id))
                if (
                    member
                    and member.voice
                    and member.voice.channel
                    and member.voice.channel.id == ch.id
                ):
                    await member.move_to(None, reason="Dashboard tempvoice kick")
            elif action == "transfer":
                if not target_id:
                    return {"ok": False, "reason": "target_id required"}
                await self.bot.db.execute(
                    "UPDATE voicemaster.channels SET owner_id = $1 WHERE channel_id = $2",
                    int(target_id),
                    channel_id,
                )
            else:
                return {"ok": False, "reason": f"unknown action '{action}'"}
        except discord.HTTPException as e:
            return {"ok": False, "reason": f"discord error: {e}"}
        return {"ok": True}

    async def _ensure_configured(self, ctx: Context) -> Any | None:
        _row = await self.bot.db.fetchrow(
            """SELECT * FROM voicemaster.configuration WHERE guild_id = $1""",
            ctx.guild.id,
        )
        return _row

    @group(
        name="voicemaster",
        example="setup",
        aliases=[
            "vm",
        ],
        description="Make temporary voice channels in your server!",
        invoke_without_command=True,
    )
    async def voicemaster(
        self,
        ctx: Context,
    ):
        return await ctx.send_help(ctx.command)

    @voicemaster.command(
        name="setup",
        aliases=[
            "set",
            "setupserver",
        ],
        description="Begin VoiceMaster server configuration setup",
    )
    @FakePerms("manage_guild")
    @cooldown(1, 300, BucketType.guild)
    async def voicemaster_setup(
        self,
        ctx: Context,
    ):
        _existing = await self._ensure_configured(ctx)
        if _existing:
            return await ctx.error(await ctx.tr("cogs.vm.setup.already_configured"))

        category = await ctx.guild.create_category(
            await ctx.tr("cogs.vm.setup.category_name"),
            reason="VoiceMaster setup: creating category",
        )
        interface_overwrites = {
            ctx.guild.default_role: discord.PermissionOverwrite(
                send_messages=False,
                add_reactions=False,
                create_public_threads=False,
                create_private_threads=False,
                send_messages_in_threads=False,
            ),
            ctx.guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                embed_links=True,
                attach_files=True,
                manage_messages=True,
                manage_channels=True,
                read_message_history=True,
            ),
        }
        interface = await category.create_text_channel(
            await ctx.tr("cogs.vm.setup.interface_channel_name"),
            overwrites=interface_overwrites,
            reason="VoiceMaster setup: creating interface channel",
        )
        channel = await category.create_voice_channel(
            await ctx.tr("cogs.vm.setup.voice_channel_name"),
            reason="VoiceMaster setup: creating voice channel",
        )

        await interface.send(view=Interface(self.bot))

        await self.bot.db.execute(
            """INSERT INTO voicemaster.configuration (guild_id, category_id, interface_id, channel_id) VALUES ($1, $2, $3, $4) ON CONFLICT (guild_id) DO UPDATE SET category_id = EXCLUDED.category_id, interface_id = EXCLUDED.interface_id, channel_id = EXCLUDED.channel_id""",
            ctx.guild.id,
            category.id,
            interface.id,
            channel.id,
        )

        return await ctx.approve(await ctx.tr("cogs.vm.setup.success"))

    _GEN_VARIANTS = {"duo": 2, "trio": 3, "squad": 4}
    _GEN_CATEGORY_NAMES = {
        "duo": "Duo Channels",
        "trio": "Trio Channels",
        "squad": "Squad Channels",
    }

    async def _create_generator(
        self,
        ctx: Context,
        variant: str,
        limit: int,
    ):
        if not await self._ensure_configured(ctx):
            await ctx.error(await ctx.tr("cogs.vm.generator.no_config"))
            return None

        label = variant.capitalize()

        existing = await self.bot.db.fetchrow(
            "SELECT id, channel_id, category_id FROM voicemaster.generators WHERE guild_id = $1 AND variant = $2",
            ctx.guild.id,
            variant,
        )
        if existing:
            ch = ctx.guild.get_channel(existing["channel_id"])
            if ch:
                await ctx.error(
                    await ctx.tr(
                        "cogs.vm.generator.already_exists", variant=label, channel=ch.mention
                    )
                )
                return None
            await self.bot.db.execute(
                "DELETE FROM voicemaster.generators WHERE id = $1", existing["id"]
            )
            stale_cat = (
                ctx.guild.get_channel(existing["category_id"]) if existing["category_id"] else None
            )
            if isinstance(stale_cat, discord.CategoryChannel) and not stale_cat.channels:
                with suppress(HTTPException):
                    await stale_cat.delete(reason="VoiceMaster: removing stale generator category")

        category = await ctx.guild.create_category(
            self._GEN_CATEGORY_NAMES.get(variant, f"{label} Channels"),
            reason=f"VoiceMaster: {variant} generator category",
        )
        name_template = "{user.display}'s " + variant
        channel = await ctx.guild.create_voice_channel(
            f"➕ {label} Generator",
            category=category,
            reason=f"VoiceMaster: {variant} generator",
        )
        await self.bot.db.execute(
            """INSERT INTO voicemaster.generators
               (guild_id, channel_id, variant, user_limit, category_id, name_template)
               VALUES ($1, $2, $3, $4, $5, $6)""",
            ctx.guild.id,
            channel.id,
            variant,
            limit,
            category.id,
            name_template,
        )
        return channel

    @voicemaster.group(
        name="generator",
        aliases=["gen", "generators"],
        description="Set up extra join-to-create generators with fixed sizes.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def voicemaster_generator(self, ctx: Context):
        return await ctx.send_help(ctx.command)

    @voicemaster_generator.command(name="duo", description="Create a Duo (2-slot) generator.")
    @FakePerms("manage_guild")
    async def voicemaster_generator_duo(self, ctx: Context):
        channel = await self._create_generator(ctx, "duo", 2)
        if channel:
            await ctx.approve(
                await ctx.tr(
                    "cogs.vm.generator.created", variant="Duo", channel=channel.mention, slots=2
                )
            )

    @voicemaster_generator.command(name="trio", description="Create a Trio (3-slot) generator.")
    @FakePerms("manage_guild")
    async def voicemaster_generator_trio(self, ctx: Context):
        channel = await self._create_generator(ctx, "trio", 3)
        if channel:
            await ctx.approve(
                await ctx.tr(
                    "cogs.vm.generator.created", variant="Trio", channel=channel.mention, slots=3
                )
            )

    @voicemaster_generator.command(
        name="squad", description="Create a Squad generator with a custom size."
    )
    @FakePerms("manage_guild")
    async def voicemaster_generator_squad(self, ctx: Context, size: int | None = 4):
        size = max(2, min(int(size), 99))
        channel = await self._create_generator(ctx, "squad", size)
        if channel:
            await ctx.approve(
                await ctx.tr(
                    "cogs.vm.generator.created",
                    variant="Squad",
                    channel=channel.mention,
                    slots=size,
                )
            )

    @voicemaster_generator.command(
        name="list", aliases=["ls"], description="List configured generators."
    )
    @FakePerms("manage_guild")
    async def voicemaster_generator_list(self, ctx: Context):
        rows = await self.bot.db.fetch(
            "SELECT channel_id, variant, user_limit FROM voicemaster.generators WHERE guild_id = $1 ORDER BY id",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("cogs.vm.generator.empty"))
        unlimited = await ctx.tr("cogs.vm.generator.unlimited")
        lines = []
        for r in rows:
            ch = ctx.guild.get_channel(r["channel_id"])
            mention = ch.mention if ch else f"`{r['channel_id']}`"
            lines.append(
                await ctx.tr(
                    "cogs.vm.generator.list_line",
                    channel=mention,
                    variant=r["variant"],
                    slots=r["user_limit"] or unlimited,
                )
            )
        embed = Embed(
            color=COLORS.NEUTRAL,
            title=await ctx.tr("cogs.vm.generator.list_title"),
            description="\n".join(lines),
        )
        return await ctx.send(embed=embed)

    @voicemaster_generator.command(
        name="remove", aliases=["delete", "rm"], description="Remove a generator."
    )
    @FakePerms("manage_guild")
    async def voicemaster_generator_remove(self, ctx: Context, *, channel: discord.VoiceChannel):
        row = await self.bot.db.fetchrow(
            "DELETE FROM voicemaster.generators WHERE guild_id = $1 AND channel_id = $2 RETURNING category_id",
            ctx.guild.id,
            channel.id,
        )
        if row is None:
            return await ctx.error(
                await ctx.tr("cogs.vm.generator.not_generator", channel=channel.mention)
            )
        category = ctx.guild.get_channel(row["category_id"]) if row["category_id"] else None
        with suppress(HTTPException):
            await channel.delete(reason="VoiceMaster: generator removed")
        if isinstance(category, discord.CategoryChannel):
            remaining = [c for c in category.channels if c.id != channel.id]
            if not remaining:
                with suppress(HTTPException):
                    await category.delete(reason="VoiceMaster: generator category removed")
        return await ctx.approve(await ctx.tr("cogs.vm.generator.removed", channel=channel.mention))

    @voicemaster.command(
        name="reset",
        aliases=[
            "unset",
            "deset",
            "resetserver",
        ],
        description="Reset server configuration for VoiceMaster",
    )
    @FakePerms("manage_guild")
    @FakePerms("manage_channels")  # Alfred: it deletes channels the config points at
    @cooldown(1, 60, BucketType.guild)
    async def voicemaster_reset(
        self,
        ctx: Context,
    ):
        if channel_ids := await self.bot.db.fetchrow(
            """DELETE FROM voicemaster.configuration WHERE guild_id = $1 RETURNING category_id, interface_id, channel_id""",
            ctx.guild.id,
        ):
            for channel in (
                channel
                for channel_id in channel_ids
                if (channel := ctx.guild.get_channel(channel_id))
            ):
                await channel.delete()

            return await ctx.approve(await ctx.tr("cogs.vm.reset.success"))
        return await ctx.error(await ctx.tr("cogs.vm.reset.not_configured"))

    @voicemaster.command(
        name="refresh",
        description="Re-render this server's VoiceMaster interface panel.",
        aliases=["resync"],
    )
    @FakePerms("manage_guild")
    async def voicemaster_refresh(
        self,
        ctx: Context,
    ) -> None:
        if await self._refresh_interface(ctx.guild):
            return await ctx.approve("Refreshed the VoiceMaster interface panel.")
        return await ctx.error(
            "No interface panel found — run `voicemaster setup` first (or I'm missing permissions in the interface channel)."
        )

    @voicemaster.command(
        name="category",
        example="Voice Channels",
        brief="2848271242682712426",
        description="Set a category for voice channels",
    )
    @FakePerms("manage_guild")
    @FakePerms("manage_channels")  # Alfred: reset deletes this category
    async def voicemaster_category(
        self,
        ctx: Context,
        *,
        channel: discord.CategoryChannel,
    ):
        _ok = await _db_update_config(self.bot, ctx.guild.id, "category_id", channel.id)
        if not _ok:
            return await ctx.error(await ctx.tr("cogs.vm.config_not_found"))

        return await ctx.approve(await ctx.tr("cogs.vm.category.success", channel=channel.name))

    @voicemaster.command(
        name="defaultrole",
        brief="@vc",
        description="Set a role that members get for being in a VM channel",
    )
    @FakePerms("manage_guild")
    @FakePerms("manage_roles")
    async def voicemaster_defaultrole(
        self,
        ctx: Context,
        *,
        role: Role,
    ):
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(await ctx.tr("cogs.vm.role_too_high"))
        if role.managed:
            return await ctx.warn(await ctx.tr("cogs.vm.role_managed"))
        if role.permissions.administrator:
            return await ctx.warn(
                f"{role.mention} has the **Administrator** permission, so it can't be the VM default role."
            )
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )
        _ok = await _db_update_config(self.bot, ctx.guild.id, "role_id", role.id)
        if not _ok:
            return await ctx.error(await ctx.tr("cogs.vm.config_not_found"))

        return await ctx.approve(await ctx.tr("cogs.vm.defaultrole.success", role=role.mention))

    @voicemaster.command(
        name="defaultregion",
        brief="india",
        description="Set the default voice channel region for new voice channels",
    )
    @FakePerms("manage_guild")
    async def voicemaster_defaultregion(
        self,
        ctx: Context,
        *,
        region: Region,
    ):
        _ok = await _db_update_config(self.bot, ctx.guild.id, "region", region)
        if not _ok:
            return await ctx.error(await ctx.tr("cogs.vm.config_not_found"))

        return await ctx.approve(await ctx.tr("cogs.vm.defaultregion.success", region=region))

    @voicemaster.command(
        name="defaultbitrate",
        brief="80kbps",
        description="Edit default bitrate for new Voice Channels",
    )
    @FakePerms("manage_guild")
    async def voicemaster_defaultbitrate(
        self,
        ctx: Context,
        *,
        bitrate: Bitrate,
    ):
        _ok = await _db_update_config(self.bot, ctx.guild.id, "bitrate", bitrate * 1000)
        if not _ok:
            return await ctx.error(await ctx.tr("cogs.vm.config_not_found"))

        return await ctx.approve(await ctx.tr("cogs.vm.defaultbitrate.success", bitrate=bitrate))

    @voicemaster.command(
        name="configuration",
        aliases=[
            "config",
            "show",
            "view",
            "info",
        ],
        description="See current configuration for current voice channel",
    )
    async def voicemaster_configuration(
        self,
        ctx: Context,
    ):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.error(await ctx.tr("cogs.vm.configuration.not_in_voice"))
        channel = ctx.author.voice.channel

        _embed = await _build_config_embed(ctx, channel, ctx.author)

        _role_permitted = [
            target
            for target, overwrite in channel.overwrites.items()
            if overwrite.connect is True and isinstance(target, discord.Role)
        ]
        _member_permitted = [
            target
            for target, overwrite in channel.overwrites.items()
            if overwrite.connect is True
            and isinstance(target, discord.Member)
            and target != ctx.author
        ]

        if _role_permitted:
            _embed.add_field(
                name=await ctx.tr("cogs.vm.configuration.permitted_roles"),
                value=", ".join(role.mention for role in _role_permitted),
                inline=False,
            )

        if _member_permitted:
            _embed.add_field(
                name=await ctx.tr("cogs.vm.configuration.permitted_members"),
                value=", ".join(m.mention for m in _member_permitted),
                inline=False,
            )

        return await ctx.send(embed=_embed)

    @voicemaster.command(
        name="claim",
        description="Claim an inactive voice channel",
    )
    async def voicemaster_claim(
        self,
        ctx: Context,
    ):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.error(await ctx.tr("cogs.vm.configuration.not_in_voice"))

        await self.bot.db.execute(
            """UPDATE voicemaster.channels SET owner_id = $2 WHERE channel_id = $1""",
            ctx.author.voice.channel.id,
            ctx.author.id,
        )

        if ctx.author.voice.channel.name.endswith("channel"):
            try:
                await ctx.author.voice.channel.edit(name=f"{ctx.author.display_name}'s channel")
            except Exception:
                pass

        return await ctx.approve(await ctx.tr("cogs.vm.claim.success"))

    @voicemaster.command(
        name="transfer",
        description="Transfer ownership of your channel to another member",
        example="wanderer",
    )
    async def voicemaster_transfer(
        self,
        ctx: Context,
        *,
        member: Member,
    ):
        if member == ctx.author or member.bot:
            return await ctx.send_help()

        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.error(await ctx.tr("cogs.vm.configuration.not_in_voice"))

        if not member.voice or member.voice.channel != ctx.author.voice.channel:
            return await ctx.error(
                await ctx.tr("cogs.vm.transfer.not_in_channel", member=str(member))
            )

        await self.bot.db.execute(
            """UPDATE voicemaster.channels SET owner_id = $2 WHERE channel_id = $1""",
            ctx.author.voice.channel.id,
            member.id,
        )

        if ctx.author.voice.channel.name.endswith("channel"):
            try:
                await ctx.author.voice.channel.edit(name=f"{member.display_name}'s channel")
            except Exception:
                pass

        return await ctx.approve(await ctx.tr("cogs.vm.transfer.success", member=member.mention))

    @voicemaster.command(
        name="name",
        example="priv channel",
        aliases=[
            "rename",
        ],
        description="Rename your voice channel",
    )
    async def voicemaster_name(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        if len(name) > 100:
            return await ctx.error(await ctx.tr("cogs.vm.name.too_long"))

        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.error(await ctx.tr("cogs.vm.configuration.not_in_voice"))

        try:
            await ctx.author.voice.channel.edit(
                name=name,
                reason=f"VoiceMaster: {ctx.author} renamed voice channel",
            )
        except HTTPException:
            return await ctx.error(await ctx.tr("cogs.vm.name.rejected"))
        except RateLimited:
            return await ctx.error(await ctx.tr("cogs.vm.name.rate_limited"))
        else:
            return await ctx.approve(await ctx.tr("cogs.vm.name.success", name=name))

    @voicemaster.command(
        name="bitrate",
        brief="80kbps",
        aliases=[
            "quality",
        ],
        description="Edit bitrate of your voice channel",
    )
    async def voicemaster_bitrate(
        self,
        ctx: Context,
        bitrate: Bitrate,
    ):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.vm.bitrate.not_in_voice"))
        await ctx.author.voice.channel.edit(
            bitrate=bitrate * 1000,
            reason=f"VoiceMaster: {ctx.author} edited voice channel bitrate",
        )

        return await ctx.approve(await ctx.tr("cogs.vm.bitrate.success", bitrate=bitrate))

    @voicemaster.command(
        name="limit",
        brief="3",
        aliases=[
            "userlimit",
        ],
        description="Edit user limit of your voice channel",
    )
    async def voicemaster_limit(
        self,
        ctx: Context,
        limit: int,
    ):
        if limit < 0:
            return await ctx.error(await ctx.tr("cogs.vm.limit.negative"))

        if limit > 99:
            return await ctx.error(await ctx.tr("cogs.vm.limit.too_high"))

        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.error(await ctx.tr("cogs.vm.configuration.not_in_voice"))

        await ctx.author.voice.channel.edit(
            user_limit=limit,
            reason=f"VoiceMaster: {ctx.author} edited voice channel user limit",
        )

        return await ctx.approve(await ctx.tr("cogs.vm.limit.success", limit=limit))

    @voicemaster.command(
        name="lock",
        description="Lock your voice channel",
    )
    async def voicemaster_lock(
        self,
        ctx: Context,
    ):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.error(await ctx.tr("cogs.vm.configuration.not_in_voice"))

        await ctx.author.voice.channel.set_permissions(
            ctx.guild.default_role,
            connect=False,
            reason=f"VoiceMaster: {ctx.author} locked voice channel",
        )

        return await ctx.approve(
            await ctx.tr("cogs.vm.lock.success", emoji=str(EMOJIS.INTERFACE.LOCK)),
        )

    @voicemaster.command(
        name="unlock",
        description="Unlock your voice channel",
    )
    async def voicemaster_unlock(
        self,
        ctx: Context,
    ):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.error(await ctx.tr("cogs.vm.configuration.not_in_voice"))

        await ctx.author.voice.channel.set_permissions(
            ctx.guild.default_role,
            connect=None,
            reason=f"VoiceMaster: {ctx.author} UNLOCKed voice channel",
        )

        return await ctx.approve(
            await ctx.tr("cogs.vm.unlock.success", emoji=str(EMOJIS.INTERFACE.UNLOCK)),
        )

    @voicemaster.command(
        name="ghost",
        description="Hide your voice channel",
        aliases=[
            "hide",
        ],
    )
    async def voicemaster_ghost(
        self,
        ctx: Context,
    ):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.error(await ctx.tr("cogs.vm.configuration.not_in_voice"))

        await ctx.author.voice.channel.set_permissions(
            ctx.guild.default_role,
            view_channel=False,
            reason=f"VoiceMaster: {ctx.author} made voice channel hidden",
        )

        return await ctx.approve(await ctx.tr("cogs.vm.ghost.success"))

    @voicemaster.command(
        name="unghost",
        description="Reveal your voice channel",
        aliases=[
            "reveal",
            "unhide",
        ],
    )
    async def voicemaster_unghost(
        self,
        ctx: Context,
    ):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.error(await ctx.tr("cogs.vm.configuration.not_in_voice"))

        await ctx.author.voice.channel.set_permissions(
            ctx.guild.default_role,
            view_channel=None,
            reason=f"VoiceMaster: {ctx.author} revealed voice channel",
        )

        return await ctx.approve(await ctx.tr("cogs.vm.unghost.success"))

    @voicemaster.command(
        name="permit",
        description="Permit a member or role to join your VC",
        brief="@wanderer",
        aliases=[
            "allow",
        ],
    )
    async def voicemaster_permit(
        self,
        ctx: Context,
        *,
        target: Member | Role,
    ):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.error(await ctx.tr("cogs.vm.configuration.not_in_voice"))

        await ctx.author.voice.channel.set_permissions(
            target,
            connect=True,
            view_channel=True,
            reason=f"VoiceMaster: {ctx.author} permitted {target} to join voice channel",
        )

        return await ctx.approve(await ctx.tr("cogs.vm.permit.success", target=target.mention))

    @voicemaster.command(
        name="reject",
        brief="@wanderer",
        description="Reject a member or role from joining your VC",
        aliases=[
            "remove",
            "deny",
            "kick",
        ],
    )
    async def voicemaster_reject(
        self,
        ctx: Context,
        *,
        target: Member | Role,
    ):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.error(await ctx.tr("cogs.vm.configuration.not_in_voice"))

        await ctx.author.voice.channel.set_permissions(
            target,
            connect=False,
            view_channel=None,
            reason=f"VoiceMaster: {ctx.author} rejected {target} from joining voice channel",
        )

        if isinstance(target, discord.Member):
            if (voice := target.voice) and voice.channel == ctx.author.voice.channel:
                await target.move_to(None)

        return await ctx.approve(await ctx.tr("cogs.vm.reject.success", target=target.mention))

    @voicemaster.group(
        name="invites",
        example="allow",
        description="Manage who can send you VoiceMaster invites",
        aliases=[
            "invite",
            "dms",
        ],
        invoke_without_command=True,
    )
    async def voicemaster_invites(
        self,
        ctx: Context,
    ):
        block_all = await self.bot.db.fetchval(
            "SELECT block_all FROM voicemaster.invite_prefs WHERE user_id = $1",
            ctx.author.id,
        )
        blocked = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM voicemaster.invite_blocks WHERE user_id = $1",
            ctx.author.id,
        )

        return await ctx.neutral(
            await ctx.tr(
                "cogs.vm.invites.status_blocked" if block_all else "cogs.vm.invites.status_open",
                blocked=f"`{blocked or 0}`",
            )
        )

    @voicemaster_invites.command(
        name="allow",
        description="Start receiving VoiceMaster invites again",
        aliases=[
            "enable",
            "on",
        ],
    )
    async def voicemaster_invites_allow(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            """INSERT INTO voicemaster.invite_prefs (user_id, block_all)
               VALUES ($1, FALSE) ON CONFLICT (user_id) DO UPDATE SET block_all = FALSE""",
            ctx.author.id,
        )
        return await ctx.approve(await ctx.tr("cogs.vm.invites.allow_all_success"))

    @voicemaster_invites.command(
        name="block",
        description="Stop receiving VoiceMaster invites entirely",
        aliases=[
            "disable",
            "off",
        ],
    )
    async def voicemaster_invites_block(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            """INSERT INTO voicemaster.invite_prefs (user_id, block_all)
               VALUES ($1, TRUE) ON CONFLICT (user_id) DO UPDATE SET block_all = TRUE""",
            ctx.author.id,
        )
        return await ctx.approve(await ctx.tr("cogs.vm.invites.block_all_success"))

    @voicemaster_invites.command(
        name="unblock",
        brief="@wanderer",
        description="Let a member send you VoiceMaster invites again",
        aliases=[
            "allowuser",
        ],
    )
    async def voicemaster_invites_unblock(
        self,
        ctx: Context,
        *,
        member: Member,
    ):
        removed = await self.bot.db.execute(
            "DELETE FROM voicemaster.invite_blocks WHERE user_id = $1 AND blocked_id = $2",
            ctx.author.id,
            member.id,
        )
        if removed == "DELETE 0":
            return await ctx.error(await ctx.tr("cogs.vm.invites.not_blocked", user=member.mention))

        return await ctx.approve(await ctx.tr("cogs.vm.invites.unblocked", user=member.mention))

    @voicemaster_invites.command(
        name="blockuser",
        brief="@wanderer",
        description="Stop a member from sending you VoiceMaster invites",
        aliases=[
            "ignore",
        ],
    )
    async def voicemaster_invites_blockuser(
        self,
        ctx: Context,
        *,
        member: Member,
    ):
        await self.bot.db.execute(
            """INSERT INTO voicemaster.invite_blocks (user_id, blocked_id)
               VALUES ($1, $2) ON CONFLICT DO NOTHING""",
            ctx.author.id,
            member.id,
        )
        return await ctx.approve(await ctx.tr("cogs.vm.invites.blocked_added", user=member.mention))

    @voicemaster_invites.command(
        name="blocked",
        description="List the members you've blocked from inviting you",
        aliases=[
            "list",
        ],
    )
    async def voicemaster_invites_blocked(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT blocked_id FROM voicemaster.invite_blocks WHERE user_id = $1",
            ctx.author.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("cogs.vm.invites.list_empty"))

        entries = [
            f"{user.mention} (`{user.id}`)"
            if (user := self.bot.get_user(row["blocked_id"]))
            else f"`{row['blocked_id']}`"
            for row in rows
        ]
        embed = Embed(
            color=COLORS.NEUTRAL,
            title=await ctx.tr("cogs.vm.invites.list_title"),
        )
        return await Paginator(ctx, entries=entries, embed=embed).start()

    @voicemaster.group(name="interface", invoke_without_command=True)
    @FakePerms("manage_guild")
    async def voicemaster_interface(self, ctx: Context):
        return await ctx.send_help(ctx.command)

    @voicemaster_interface.command(name="send")
    @FakePerms("manage_guild")
    @FakePerms("manage_channels")  # Alfred: reset deletes the interface channel
    async def voicemaster_interface_send(
        self, ctx: Context, channel: discord.TextChannel = None, *, custom: str = None
    ):
        channel = channel or ctx.channel
        is_custom = custom == "--custom"

        row = await self.bot.db.fetchrow(
            "SELECT interface_id FROM voicemaster.configuration WHERE guild_id = $1", ctx.guild.id
        )

        if is_custom:
            templates = await self.bot.db.fetch(
                "SELECT name FROM voicemaster.interface_templates WHERE guild_id = $1", ctx.guild.id
            )
            if not templates:
                return await ctx.error(
                    "There are no custom interface templates created for this server."
                )

            options = [
                discord.SelectOption(label=t["name"], value=t["name"]) for t in templates[:25]
            ]

            class CustomTemplateSelect(discord.ui.Select):
                def __init__(
                    self,
                    bot,
                    target: discord.TextChannel,
                ):
                    super().__init__(
                        placeholder="Select an interface template to apply...", options=options
                    )
                    self.bot = bot
                    self.target = target

                async def callback(self, interaction: discord.Interaction):
                    # Alfred: the picker is a public message; only admins may use it.
                    p = interaction.user.guild_permissions
                    if not (p.manage_guild and p.manage_channels):
                        return await interaction.response.send_message(
                            "You need Manage Server and Manage Channels.", ephemeral=True
                        )
                    template_name = self.values[0]
                    await self.bot.db.execute(
                        """
                        INSERT INTO voicemaster.configuration (guild_id, interface_id, interface_template)
                        VALUES ($1, $2, $3)
                        ON CONFLICT (guild_id) DO UPDATE SET interface_id = $2, interface_template = $3
                        """,
                        interaction.guild.id,
                        self.target.id,
                        template_name,
                    )

                    template_row = await self.bot.db.fetchrow(
                        "SELECT layout FROM voicemaster.interface_templates WHERE guild_id = $1 AND name = $2",
                        interaction.guild.id,
                        template_name,
                    )
                    import json

                    from .builder import build_custom_interface_view

                    layout = json.loads(template_row["layout"])
                    view = build_custom_interface_view(self.bot, layout)

                    await interaction.response.send_message(
                        f"Applied template **{template_name}** in {self.target.mention}!",
                        ephemeral=True,
                    )
                    await self.target.send(view=view)
                    with suppress(discord.HTTPException):
                        await interaction.message.delete()

            view = discord.ui.View()
            view.add_item(CustomTemplateSelect(self.bot, channel))

            if not isinstance(ctx.embed_settings, dict) or not ctx.embed_settings:
                await ctx.load_settings()

            embed = Embed(
                color=ctx.color,
                description=(
                    f"{ctx._emoji('approve')} {ctx.author.mention}: "
                    f"Pick a template below — it'll be sent in {channel.mention}"
                ),
            )
            return await ctx.send(embed=embed, view=view)

        conf = await self.bot.db.fetchrow(
            "SELECT interface_template FROM voicemaster.configuration WHERE guild_id = $1",
            ctx.guild.id,
        )

        view = None
        if conf and "interface_template" in conf and conf["interface_template"]:
            template_row = await self.bot.db.fetchrow(
                "SELECT layout FROM voicemaster.interface_templates WHERE guild_id = $1 AND name = $2",
                ctx.guild.id,
                conf["interface_template"],
            )
            if template_row:
                import json

                from .builder import build_custom_interface_view

                layout = json.loads(template_row["layout"])
                view = build_custom_interface_view(self.bot, layout)

        msg = await channel.send(view=view or Interface(self.bot))

        await self.bot.db.execute(
            """
            INSERT INTO voicemaster.configuration (guild_id, interface_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET interface_id = $2
            """,
            ctx.guild.id,
            msg.channel.id,
        )
        await ctx.approve(f"Sent the interface in {channel.mention}")

    @voicemaster_interface.command(name="move")
    @FakePerms("manage_guild")
    @FakePerms("manage_channels")  # Alfred: reset deletes the interface channel
    async def voicemaster_interface_move(self, ctx: Context, channel: discord.TextChannel):
        row = await self.bot.db.fetchrow(
            "SELECT interface_id FROM voicemaster.configuration WHERE guild_id = $1", ctx.guild.id
        )
        if row and row["interface_id"]:
            old_channel = ctx.guild.get_channel(row["interface_id"])
            if old_channel:
                try:
                    async for msg in old_channel.history(limit=50):
                        if msg.author.id == self.bot.user.id and msg.components:
                            await msg.delete()
                            break
                except Exception:
                    pass
        await self.voicemaster_interface_send(ctx, channel=channel)

    @voicemaster_interface.group(name="template", invoke_without_command=True)
    @FakePerms("manage_guild")
    async def voicemaster_interface_template(self, ctx: Context):
        return await ctx.send_help(ctx.command)

    @voicemaster_interface_template.command(name="create")
    @FakePerms("manage_guild")
    async def voicemaster_interface_template_create(self, ctx: Context, name: str):
        # Alfred: templates are made in slug's web builder on its own site; Alfred's
        # website (and so this builder) arrives in Phase 9.
        return await ctx.warn(
            "The interface template builder comes with Alfred's website (Phase 9). "
            "Until then, `voicemaster interface send` posts the default interface."
        )

    @voicemaster_interface_template.command(name="list")
    @FakePerms("manage_guild")
    async def voicemaster_interface_template_list(self, ctx: Context):
        templates = await self.bot.db.fetch(
            "SELECT name FROM voicemaster.interface_templates WHERE guild_id = $1", ctx.guild.id
        )
        if not templates:
            return await ctx.error(
                "There are no custom interface templates created for this server."
            )

        desc = "\\n".join(f"`{i + 1}.` {t['name']}" for i, t in enumerate(templates))
        embed = discord.Embed(
            color=COLORS.VOICEMASTER, title="VoiceMaster Interface Templates", description=desc
        )
        await ctx.send(embed=embed)

    @voicemaster_interface_template.command(name="remove", aliases=["delete"])
    @FakePerms("manage_guild")
    async def voicemaster_interface_template_remove(self, ctx: Context, name: str):
        deleted = await self.bot.db.execute(
            "DELETE FROM voicemaster.interface_templates WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if deleted == "DELETE 0":
            return await ctx.error(f"Template `{name}` does not exist.")

        await ctx.approve(f"Successfully deleted template `{name}`.")
