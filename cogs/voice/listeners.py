# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
"""VoiceMaster's voice events: create temporary channels from generators, waiting rooms,
delete empty channels, and the owner-left claim grace period.

From slug's extensions/events/voice/voice.py; only the VoiceMaster parts. Its voice XP
code is already in cogs/setup/listeners/leveling.py.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from contextlib import suppress as _suppress
from typing import (
    TYPE_CHECKING,
    Any,
)

import discord
from discord import (
    HTTPException,
    VoiceChannel,
    VoiceState,
)
from discord.ext import tasks
from discord.ext.commands import Cog

from bot.slug.compat import COLORS, EMOJIS, log, resolve_locale, tr
from cogs.voice.interface import log_event

if TYPE_CHECKING:
    from bot.slug.compat import Slug


class WaitingRoomView(discord.ui.View):
    def __init__(
        self,
        bot: Slug,
        requester_id: int,
        main_id: int,
        accept_label: str,
        deny_label: str,
    ) -> None:
        super().__init__(timeout=600)
        self.bot = bot
        self.requester_id = requester_id
        self.main_id = main_id
        self.accept.label = accept_label
        self.accept.emoji = EMOJIS.CONTEXT.APPROVE
        self.deny.label = deny_label
        self.deny.emoji = EMOJIS.CONTEXT.DENY

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        owner_id = await self.bot.db.fetchval(
            "SELECT owner_id FROM voicemaster.channels WHERE channel_id = $1", self.main_id
        )
        if interaction.user.id != owner_id:
            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            await interaction.response.send_message(
                await tr("cogs.vm.waiting.not_owner", locale=locale), ephemeral=True
            )
            return False
        return True

    async def _resolve(self, interaction: discord.Interaction, accepted: bool) -> None:
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        main = self.bot.get_channel(self.main_id)
        requester = interaction.guild.get_member(self.requester_id) if interaction.guild else None

        if accepted:
            if main and requester:
                with _suppress(Exception):
                    await main.set_permissions(requester, connect=True, view_channel=True)
                    await requester.move_to(main, reason="VoiceMaster: waiting room accepted")
            msg = await tr(
                "cogs.vm.waiting.accepted",
                locale=locale,
                user=requester.mention if requester else "user",
            )
        else:
            if main and requester:
                with _suppress(Exception):
                    await main.set_permissions(requester, connect=False)
                with _suppress(Exception):
                    await requester.move_to(None, reason="VoiceMaster: waiting room denied")
            msg = await tr(
                "cogs.vm.waiting.denied",
                locale=locale,
                user=requester.mention if requester else "user",
            )

        await log_event(
            self.bot,
            interaction.guild.id,
            self.main_id,
            interaction.user.id,
            "waiting_accepted" if accepted else "waiting_denied",
            str(requester) if requester else str(self.requester_id),
        )

        for child in self.children:
            child.disabled = True
        self.stop()

        with _suppress(Exception):
            await interaction.response.edit_message(view=self)
        with _suppress(Exception):
            await interaction.followup.send(msg, ephemeral=True)

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._resolve(interaction, True)

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def deny(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._resolve(interaction, False)


_CHANNEL_RESOLVE_FLAGS: dict[str, int] = {
    "CREATE": 0b0001,
    "DESTROY": 0b0010,
    "TRANSFER": 0b0100,
    "ROLE_SYNC": 0b1000,
}


def _resolve_op(before: VoiceState | None, after: VoiceState | None) -> int:
    _flags = 0
    if after and after.channel and (not before or before.channel != after.channel):
        _flags |= _CHANNEL_RESOLVE_FLAGS["CREATE"]
    if (
        before
        and before.channel
        and (not after or not after.channel or before.channel != after.channel)
    ):
        _flags |= _CHANNEL_RESOLVE_FLAGS["DESTROY"]
    return _flags


class VoiceEvents(Cog):
    def __init__(self, bot: Slug) -> None:
        self.bot: Slug = bot
        self._creation_lock: dict[int, asyncio.Lock] = {}
        self._pending_deletions: dict[int, bool] = {}
        self._claim_grace_tick.start()

    async def cog_unload(self) -> None:
        self._claim_grace_tick.cancel()

    def _get_lock(self, guild_id: int) -> asyncio.Lock:
        if guild_id not in self._creation_lock:
            self._creation_lock[guild_id] = asyncio.Lock()
        return self._creation_lock[guild_id]

    async def _fetch_vm_config(self, guild_id: int) -> Any | None:
        _result = await self.bot.db.fetchrow(
            """SELECT * FROM voicemaster.configuration WHERE guild_id = $1""",
            guild_id,
        )
        return _result if _result else None

    async def _is_vm_channel(self, channel_id: int) -> bool:
        return await self.bot.db.fetchval(
            """SELECT EXISTS(SELECT 1 FROM voicemaster.channels WHERE channel_id = $1)""",
            channel_id,
        )

    async def _register_channel(self, guild_id: int, channel_id: int, owner_id: int) -> None:
        await self.bot.db.execute(
            """INSERT INTO voicemaster.channels (guild_id, channel_id, owner_id)
            VALUES ($1, $2, $3)""",
            guild_id,
            channel_id,
            owner_id,
        )
        await log_event(self.bot, guild_id, channel_id, owner_id, "created")

    async def _unregister_channel(self, channel_id: int) -> None:
        await self.bot.db.execute(
            "DELETE FROM voicemaster.channels WHERE channel_id = $1",
            channel_id,
        )
        await self.bot.db.execute(
            "DELETE FROM voicemaster.channel_logs WHERE channel_id = $1",
            channel_id,
        )

    async def _get_channel_owner(self, channel_id: int) -> int | None:
        return await self.bot.db.fetchval(
            "SELECT owner_id FROM voicemaster.channels WHERE channel_id = $1",
            channel_id,
        )

    async def _transfer_ownership(self, channel_id: int, new_owner_id: int) -> None:
        row = await self.bot.db.fetchrow(
            """UPDATE voicemaster.channels SET owner_id = $2 WHERE channel_id = $1
               RETURNING guild_id""",
            channel_id,
            new_owner_id,
        )
        if row:
            await log_event(self.bot, row["guild_id"], channel_id, new_owner_id, "transferred")

    @Cog.listener("on_voice_state_update")
    async def create_channel(
        self,
        member: discord.Member,
        before: VoiceState,
        after: VoiceState,
    ):
        if member.bot:
            return
        _op = _resolve_op(before, after)
        if not (_op & _CHANNEL_RESOLVE_FLAGS["CREATE"]):
            return

        channel = after.channel

        if channel is None:
            return

        if before and before.channel and before.channel == channel:
            return

        if await self._is_vm_channel(channel.id):
            if await self._get_channel_owner(channel.id) == member.id:
                await self.bot.db.execute(
                    """UPDATE voicemaster.channels
                       SET owner_left_at = NULL, claim_grace_until = NULL, claimed_by = NULL
                       WHERE channel_id = $1""",
                    channel.id,
                )
            return

        _wr_main = await self.bot.db.fetchrow(
            "SELECT channel_id, owner_id FROM voicemaster.channels WHERE waiting_room_id = $1",
            channel.id,
        )
        if _wr_main:
            await self._handle_waiting_join(member, channel, _wr_main)
            return

        configuration = await self._fetch_vm_config(member.guild.id)
        if not configuration:
            return

        _jtc_id = configuration.get("channel_id")
        _generator = None
        if _jtc_id != channel.id:
            _generator = await self.bot.db.fetchrow(
                "SELECT * FROM voicemaster.generators WHERE channel_id = $1",
                channel.id,
            )
            if not _generator:
                return

        if await self.bot.ratelimiter.is_rate_limited(
            f"rl:vm:create:{member.id}", limit=1, window=10
        ):
            try:
                await member.move_to(None)
            except HTTPException:
                pass
            return

        _guild_limit = int(member.guild.bitrate_limit)
        _configured_br = configuration.get("bitrate")
        _bitrate = (
            min(int(_configured_br), _guild_limit)
            if _configured_br and isinstance(_configured_br, int)
            else _guild_limit
        )

        _cat_id = (_generator and _generator["category_id"]) or configuration.get("category_id")
        _category = (member.guild.get_channel(_cat_id) if _cat_id else None) or channel.category

        _tpl = (
            (_generator and _generator["name_template"])
            or configuration.get("name_template")
            or "{user.display}'s channel"
        )
        _name = (
            _tpl.replace("{user.display}", member.display_name)
            .replace("{user.name}", member.name)
            .replace("{user.mention}", member.mention)
            .replace("{user.id}", str(member.id))
            .replace("{user}", member.display_name)
        )[:100] or f"{member.display_name}'s channel"

        _user_limit = int(_generator["user_limit"]) if _generator else 0

        channel = await member.guild.create_voice_channel(
            name=_name,
            category=_category,
            bitrate=_bitrate,
            rtc_region=configuration.get("region"),
            user_limit=_user_limit,
            reason=f"VoiceMaster: Created a voice channel for {member}",
        )

        try:
            await member.move_to(
                channel,
                reason="VoiceMaster: Created their own voice channel",
            )
        except HTTPException:
            await channel.delete(reason="VoiceMaster: Failed to move member")
            return

        await channel.set_permissions(
            member,
            connect=True,
            view_channel=True,
            reason=f"VoiceMaster: {member} created a new voice channel",
        )

        await self._register_channel(member.guild.id, channel.id, member.id)

        try:
            from cogs.voice.interface import Interface, InterfaceButtons

            try:
                await channel.send(view=Interface(self.bot))
            except Exception:
                await channel.send(view=InterfaceButtons(self.bot))
        except Exception as exc:
            log.warning("Failed to send VoiceMaster interface in VC %s: %s", channel.id, exc)

        _role_id = configuration.get("role_id")
        if _role_id:
            _role = member.guild.get_role(_role_id)
            if (
                _role
                and _role not in member.roles
                and _role.is_assignable()
                and not _role.permissions.administrator
            ):
                try:
                    await member.add_roles(
                        _role,
                        reason="VoiceMaster: Gave the owner the default role",
                    )
                except Exception:
                    pass

    async def _handle_waiting_join(
        self,
        member: discord.Member,
        waiting_channel: VoiceChannel,
        main_row: Any,
    ) -> None:
        main = self.bot.get_channel(main_row["channel_id"])
        if not main:
            return
        owner = member.guild.get_member(main_row["owner_id"])
        locale = await resolve_locale(self.bot, guild_id=member.guild.id)
        embed = discord.Embed(
            color=COLORS.NEUTRAL,
            description=await tr("cogs.vm.waiting.request", locale=locale, user=member.mention),
        )
        view = WaitingRoomView(
            self.bot,
            member.id,
            main.id,
            accept_label=await tr("cogs.vm.waiting.accept_label", locale=locale),
            deny_label=await tr("cogs.vm.waiting.deny_label", locale=locale),
        )
        content = owner.mention if owner else None
        with _suppress(Exception):
            await main.send(content=content, embed=embed, view=view)

    @Cog.listener("on_voice_state_update")
    async def remove_channel(
        self,
        member: discord.Member,
        before: VoiceState,
        after: VoiceState,
    ):
        _op = _resolve_op(before, after)
        if not (_op & _CHANNEL_RESOLVE_FLAGS["DESTROY"]):
            return
        if not before.channel:
            return
        if after and after.channel and before.channel == after.channel:
            return

        _role_id = await self.bot.db.fetchval(
            """SELECT role_id FROM voicemaster.configuration WHERE guild_id = $1""",
            member.guild.id,
        )
        if _role_id and _role_id in (r.id for r in member.roles):
            try:
                _role_obj = member.guild.get_role(_role_id)
                if _role_obj:
                    await member.remove_roles(
                        _role_obj,
                        reason="VoiceMaster: Removed the default role",
                    )
            except Exception:
                pass

        if not await self._is_vm_channel(before.channel.id):
            return

        _current = self.bot.get_channel(before.channel.id)
        if not _current:
            await self._unregister_channel(before.channel.id)
            return

        _non_bot = [m for m in _current.members if not m.bot]

        if _non_bot:
            _owner_id = await self._get_channel_owner(before.channel.id)
            if member.id == _owner_id:
                await self.bot.db.execute(
                    """UPDATE voicemaster.channels SET owner_left_at = NOW()
                       WHERE channel_id = $1 AND owner_left_at IS NULL""",
                    before.channel.id,
                )
            return

        _wr_id = await self.bot.db.fetchval(
            "SELECT waiting_room_id FROM voicemaster.channels WHERE channel_id = $1",
            before.channel.id,
        )

        try:
            await _current.delete(reason="VoiceMaster: Channel empty")
        except HTTPException:
            pass

        if _wr_id:
            _wr = self.bot.get_channel(_wr_id)
            if _wr:
                with _suppress(HTTPException):
                    await _wr.delete(reason="VoiceMaster: main channel deleted")

        await self._unregister_channel(before.channel.id)

    @tasks.loop(seconds=5.0)
    async def _claim_grace_tick(self) -> None:
        rows = await self.bot.db.fetch(
            """SELECT channel_id, owner_id, claimed_by FROM voicemaster.channels
               WHERE claim_grace_until IS NOT NULL AND claim_grace_until <= NOW()"""
        )
        for row in rows:
            channel = self.bot.get_channel(row["channel_id"])
            claimant = (
                channel.guild.get_member(row["claimed_by"])
                if channel and row["claimed_by"]
                else None
            )
            owner_present = channel and any(m.id == row["owner_id"] for m in channel.members)
            if not channel or owner_present or not claimant or claimant not in channel.members:
                await self.bot.db.execute(
                    """UPDATE voicemaster.channels
                       SET claim_grace_until = NULL, claimed_by = NULL
                       WHERE channel_id = $1""",
                    row["channel_id"],
                )
                continue
            await self.bot.db.execute(
                """UPDATE voicemaster.channels
                   SET owner_id = $2, owner_left_at = NULL,
                       claim_grace_until = NULL, claimed_by = NULL
                   WHERE channel_id = $1""",
                row["channel_id"],
                row["claimed_by"],
            )
            if channel.name.endswith("channel"):
                with suppress(Exception):
                    await channel.edit(name=f"{claimant.display_name}'s channel")

    @_claim_grace_tick.before_loop
    async def _before_claim_grace_tick(self) -> None:
        await self.bot.wait_until_ready()
