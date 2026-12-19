# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from contextlib import suppress

import discord
from discord import (
    ButtonStyle,
    Embed,
    Guild,
    Interaction,
    InteractionResponded,
    InviteTarget,
    Member,
    PartialEmoji,
    Role,
    SelectOption,
    VoiceChannel,
    WebhookMessage,
)
from discord.ui import (
    ActionRow,
    Button,
    Container,
    Label,
    LayoutView,
    Modal,
    Select,
    Separator,
    TextDisplay,
    TextInput,
    UserSelect,
    View,
    button,
)
from discord.utils import format_dt, utcnow

from bot.slug.compat import COLORS, EMOJIS, Slug, activity_types, plural, resolve_locale, tr


class InterfaceEmoji:
    bindings = {
        "voicemaster:lock": ("LOCK", "🔒"),
        "voicemaster:unlock": ("UNLOCK", "🔓"),
        "voicemaster:ghost": ("GHOST", "👻"),
        "voicemaster:reveal": ("REVEAL", "👁️"),
        "voicemaster:claim": ("CLAIM", "🎙️"),
        "voicemaster:disconnect": ("KICK", "🔨"),
        "voicemaster:activity": ("ACTIVITY", "🎮"),
        "voicemaster:information": ("INFO", "ℹ️"),
        "voicemaster:increase": ("INCREASE", "➕"),
        "voicemaster:decrease": ("DECREASE", "➖"),
        "voicemaster:region": ("REGION", "🌐"),
        "voicemaster:invite": ("LINK", "🔗"),
        "voicemaster:waitingroom": ("WAITINGROOM", "🛋️"),
        "voicemaster:bitrate": ("BITRATE", "📶"),
        "voicemaster:logs": ("LOGS", "📋"),
        "voicemaster:limit": ("LIMIT", "👥"),
        "voicemaster:permit": ("INVITE", "📨"),
        "voicemaster:transfer": ("TRANSFER", "🔁"),
    }

    @classmethod
    def resolve(cls, custom_id):
        entry = cls.bindings.get(custom_id)
        if not entry:
            return None
        attr, fallback = entry
        value = getattr(EMOJIS.INTERFACE, attr, None)
        if isinstance(value, str) and value.startswith("<"):
            try:
                return PartialEmoji.from_str(value)
            except Exception:
                pass
        return value or fallback


async def _interaction_embed_response(
    interaction: Interaction,
    description: str,
    *,
    color=None,
    ephemeral: bool = True,
    view: View = None,
):
    _color = color or COLORS.NEUTRAL
    _embed = Embed(color=_color, description=description)
    _kwargs = {"embed": _embed, "ephemeral": ephemeral}
    if view is not None:
        _kwargs["view"] = view

    if interaction.response.is_done():
        return await interaction.followup.send(**_kwargs)
    try:
        await interaction.response.send_message(**_kwargs)
    except discord.HTTPException as exc:
        if exc.code == 40060:
            return await interaction.followup.send(**_kwargs)
        raise
    return await interaction.original_response()


async def _iw(interaction: Interaction, msg: str, *, emoji: str = None, **kw):
    _e = emoji if emoji else EMOJIS.CONTEXT.WARN
    return await _interaction_embed_response(
        interaction,
        f"{_e} {interaction.user.mention}: {msg}",
        color=COLORS.NEUTRAL,
        **kw,
    )


async def _ia(interaction: Interaction, msg: str, **kw):
    return await _interaction_embed_response(
        interaction,
        f"{EMOJIS.CONTEXT.APPROVE} {interaction.user.mention}: {msg}",
        color=COLORS.NEUTRAL,
        **kw,
    )


async def _in(interaction: Interaction, msg: str, *, emoji: str = None, view: View = None, **kw):
    _e = emoji if emoji else EMOJIS.CONTEXT.NEUTRAL
    return await _interaction_embed_response(
        interaction,
        f"{_e} {interaction.user.mention}: {msg}",
        color=COLORS.NEUTRAL,
        view=view,
        **kw,
    )


class DisconnectMembers(Select):
    def __init__(self, member: Member):
        self.member: Member = member
        self.guild: Guild = member.guild
        self.channel: VoiceChannel = member.voice.channel
        super().__init__(
            placeholder="Select members...",
            min_values=1,
            max_values=len(self.channel.members),
            options=[
                SelectOption(
                    value=member.id,
                    label=f"{member} ({member.id})",
                    emoji="👤",
                )
                for member in self.channel.members
            ],
        )


class ActivitySelection(Select):
    def __init__(self, member: Member):
        self.member: Member = member
        self.guild: Guild = member.guild
        self.channel: VoiceChannel = member.voice.channel
        super().__init__(
            placeholder="Choose an activity...",
            min_values=1,
            max_values=1,
            options=[
                SelectOption(
                    value=activity["id"],
                    label=activity["name"],
                    emoji=activity["emoji"],
                )
                for activity in activity_types
            ],
        )


_REGIONS = [
    ("Automatic", "auto"),
    ("Brazil", "brazil"),
    ("Hong Kong", "hongkong"),
    ("India", "india"),
    ("Japan", "japan"),
    ("Rotterdam", "rotterdam"),
    ("Russia", "russia"),
    ("Singapore", "singapore"),
    ("South Africa", "southafrica"),
    ("Sydney", "sydney"),
    ("US Central", "us-central"),
    ("US East", "us-east"),
    ("US South", "us-south"),
    ("US West", "us-west"),
]


class RegionSelection(Select):
    def __init__(self, member: Member):
        self.member: Member = member
        self.channel: VoiceChannel = member.voice.channel
        super().__init__(
            placeholder="Choose a channel region...",
            min_values=1,
            max_values=1,
            options=[
                SelectOption(label=label, value=value, emoji="🌐") for label, value in _REGIONS
            ],
        )


class CallbackButton(Button):
    def __init__(self, handler, **kwargs):
        super().__init__(**kwargs)
        self.handler = handler

    async def callback(self, interaction: Interaction):
        return await self.handler(interaction, self.view)


async def _block_inviter(interaction: Interaction, view: "InviteResponseView") -> None:
    locale = await resolve_locale(interaction.client, user_id=interaction.user.id)
    await interaction.client.db.execute(
        """INSERT INTO voicemaster.invite_blocks (user_id, blocked_id)
           VALUES ($1, $2) ON CONFLICT DO NOTHING""",
        interaction.user.id,
        view.inviter_id,
    )
    await interaction.response.send_message(
        await tr("cogs.vm.interface.invite_blocked_inviter", locale=locale), ephemeral=True
    )


async def _block_invites(interaction: Interaction, view: "InviteResponseView") -> None:
    locale = await resolve_locale(interaction.client, user_id=interaction.user.id)
    await interaction.client.db.execute(
        """INSERT INTO voicemaster.invite_prefs (user_id, block_all)
           VALUES ($1, TRUE) ON CONFLICT (user_id) DO UPDATE SET block_all = TRUE""",
        interaction.user.id,
    )
    await interaction.response.send_message(
        await tr("cogs.vm.interface.invite_blocked_all", locale=locale), ephemeral=True
    )


class InviteResponseView(LayoutView):
    def __init__(
        self,
        inviter_id: int,
        *,
        title: str,
        body: str,
        join_label: str,
        block_inviter_label: str,
        block_invites_label: str,
        invite_url: str,
    ):
        super().__init__(timeout=86400)
        self.inviter_id: int = inviter_id

        container = Container()
        container.add_item(TextDisplay(f"### {title}\n{body}"))
        container.add_item(Separator())

        row = ActionRow()
        row.add_item(
            CallbackButton(
                _block_inviter,
                label=block_inviter_label,
                emoji=EMOJIS.CONTEXT.DENY,
                style=ButtonStyle.secondary,
            )
        )
        row.add_item(
            CallbackButton(
                _block_invites,
                label=block_invites_label,
                emoji=EMOJIS.INTERFACE.LOCK,
                style=ButtonStyle.secondary,
            )
        )
        row.add_item(
            Button(
                style=ButtonStyle.link,
                label=join_label,
                emoji=EMOJIS.INTERFACE.LINK,
                url=invite_url,
            )
        )
        container.add_item(row)

        self.add_item(container)


class InviteUserSelect(UserSelect):
    def __init__(self, member: Member, channel: VoiceChannel):
        self.member: Member = member
        self.channel: VoiceChannel = channel
        super().__init__(
            placeholder="Selected user will be invited to join",
            min_values=1,
            max_values=1,
        )


async def _submit_invite(
    interaction: Interaction, member: Member, component: UserSelect
) -> WebhookMessage:
    await interaction.response.defer(ephemeral=True)
    locale = await resolve_locale(
        interaction.client,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )
    target = component.values[0]
    bot = interaction.client
    channel = member.voice.channel if member.voice else None
    if not channel:
        return await _iw(interaction, await tr("cogs.vm.interface.not_in_voice", locale=locale))
    if target.bot or target.id == member.id:
        return await _iw(interaction, await tr("cogs.vm.interface.invite_invalid", locale=locale))

    block_all = await bot.db.fetchval(
        "SELECT block_all FROM voicemaster.invite_prefs WHERE user_id = $1", target.id
    )
    blocked = await bot.db.fetchval(
        "SELECT 1 FROM voicemaster.invite_blocks WHERE user_id = $1 AND blocked_id = $2",
        target.id,
        member.id,
    )
    if block_all or blocked:
        return await _iw(
            interaction,
            await tr("cogs.vm.interface.invite_blocked", locale=locale, user=target.mention),
        )

    try:
        invite = await channel.create_invite(
            max_age=900,
            max_uses=1,
            reason=f"VoiceMaster: invite from {member}",
        )
    except Exception:
        return await _iw(interaction, await tr("cogs.vm.interface.invite_failed", locale=locale))

    target_locale = await resolve_locale(bot, user_id=target.id)
    view = InviteResponseView(
        member.id,
        title=await tr("cogs.vm.interface.invite_title", locale=target_locale),
        body=await tr(
            "cogs.vm.interface.invite_body",
            locale=target_locale,
            inviter=member.mention,
            channel=f"{channel.guild.name} > {channel.mention}",
        ),
        join_label=await tr("cogs.vm.interface.invite_join", locale=target_locale),
        block_inviter_label=await tr(
            "cogs.vm.interface.invite_block_inviter", locale=target_locale
        ),
        block_invites_label=await tr("cogs.vm.interface.invite_block_all", locale=target_locale),
        invite_url=invite.url,
    )
    try:
        await target.send(view=view)
    except Exception:
        return await _iw(
            interaction,
            await tr("cogs.vm.interface.invite_dm_failed", locale=locale, user=target.mention),
        )
    return await _ia(
        interaction, await tr("cogs.vm.interface.invite_sent", locale=locale, user=target.mention)
    )


async def _still_owner(interaction: Interaction) -> bool:
    """Alfred: a modal acts on the submitter's voice channel at submit time, which may not be
    the channel that passed InterfaceChecks when it opened (they can move in between)."""
    voice = getattr(interaction.user, "voice", None)
    channel = voice.channel if voice else None
    owner_id = channel and await interaction.client.db.fetchval(
        "SELECT owner_id FROM voicemaster.channels WHERE channel_id = $1", channel.id
    )
    if owner_id == interaction.user.id:
        return True
    locale = await resolve_locale(
        interaction.client,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )
    await _iw(interaction, await tr("cogs.vm.interface.no_ownership", locale=locale))
    return False


class SelectModal(Modal):
    def __init__(
        self,
        *,
        title: str,
        label: str,
        component,
        handler,
        member: Member,
        description: str = None,
    ):
        super().__init__(title=title, timeout=600)
        self.component = component
        self.handler = handler
        self.member: Member = member
        self.add_item(Label(text=label, description=description, component=component))

    async def on_submit(self, interaction: Interaction) -> WebhookMessage:
        if not await _still_owner(interaction):
            return None
        return await self.handler(interaction, self.member, self.component)


async def _submit_region(
    interaction: Interaction, member: Member, component: Select
) -> WebhookMessage:
    await interaction.response.defer(ephemeral=True)
    locale = await resolve_locale(
        interaction.client,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )
    channel = member.voice.channel if member.voice else None
    if not channel:
        return await _iw(interaction, await tr("cogs.vm.interface.not_in_voice", locale=locale))

    value = component.values[0]
    region = None if value == "auto" else value
    try:
        await channel.edit(
            rtc_region=region,
            reason=f"VoiceMaster: {member} changed channel region",
        )
    except Exception:
        return await _iw(interaction, await tr("cogs.vm.interface.region_failed", locale=locale))

    label = next((n for n, v in _REGIONS if v == value), value)
    await _log(interaction.client, interaction, "region", label)
    return await _ia(
        interaction, await tr("cogs.vm.interface.region_set", locale=locale, region=f"**{label}**")
    )


async def _submit_activity(
    interaction: Interaction, member: Member, component: Select
) -> WebhookMessage:
    await interaction.response.defer(ephemeral=True)
    locale = await resolve_locale(
        interaction.client,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )
    channel = member.voice.channel if member.voice else None
    if not channel:
        return await _iw(interaction, await tr("cogs.vm.interface.not_in_voice", locale=locale))

    try:
        invite = await channel.create_invite(
            max_age=0,
            target_type=InviteTarget.embedded_application,
            target_application_id=int(component.values[0]),
            reason=f"VoiceMaster: {member} started an activity",
        )
    except Exception:
        return await _iw(
            interaction, await tr("cogs.vm.activity_selection.invite_failed", locale=locale)
        )

    await _log(interaction.client, interaction, "activity")
    return await interaction.followup.send(
        await tr("cogs.vm.activity_selection.join_activity", locale=locale, invite=invite),
        ephemeral=True,
    )


async def _submit_disconnect(
    interaction: Interaction, member: Member, component: Select
) -> WebhookMessage:
    await interaction.response.defer(ephemeral=True)
    locale = await resolve_locale(
        interaction.client,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )
    channel = member.voice.channel if member.voice else None
    if not channel:
        return await _iw(interaction, await tr("cogs.vm.interface.not_in_voice", locale=locale))

    disconnected, failed = 0, 0
    for member_id in component.values:
        target = member.guild.get_member(int(member_id))
        if not target:
            continue
        if target == member or not target.voice or target.voice.channel != channel:
            failed += 1
            continue
        try:
            await target.move_to(None)
        except Exception:
            failed += 1
        else:
            disconnected += 1

    await _log(interaction.client, interaction, "disconnect", str(disconnected))
    return await _ia(
        interaction,
        await tr(
            "cogs.vm.disconnect_members.success",
            locale=locale,
            disconnected=plural(disconnected, md="`"),
            failed=f"`{failed}`",
        ),
    )


_BITRATE_STEPS = [8, 16, 32, 64, 96, 128, 160, 256, 384]


class BitrateSelection(Select):
    def __init__(self, member: Member):
        self.member: Member = member
        self.channel: VoiceChannel = member.voice.channel
        limit = int(member.guild.bitrate_limit / 1000)
        current = int(self.channel.bitrate / 1000)
        options = [
            SelectOption(
                label=f"{value} kbps",
                value=str(value),
                default=value == current,
            )
            for value in _BITRATE_STEPS
            if value <= limit
        ]
        if not any(int(option.value) == current for option in options):
            options.append(SelectOption(label=f"{current} kbps", value=str(current), default=True))
        super().__init__(
            placeholder="Choose a bitrate...",
            min_values=1,
            max_values=1,
            options=options[:25],
        )


class LimitModal(Modal, title="User Limit"):
    def __init__(self, member: Member, label: str, current: int):
        super().__init__(timeout=600)
        self.member: Member = member
        self.field = TextInput(
            placeholder="0-99 (0 removes the limit)",
            default=str(current),
            min_length=1,
            max_length=2,
            required=True,
        )
        self.add_item(Label(text=label, component=self.field))

    async def on_submit(self, interaction: Interaction) -> WebhookMessage:
        if not await _still_owner(interaction):
            return None
        await interaction.response.defer(ephemeral=True)
        locale = await resolve_locale(
            interaction.client,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        channel = self.member.voice.channel if self.member.voice else None
        if not channel:
            return await _iw(interaction, await tr("cogs.vm.interface.not_in_voice", locale=locale))

        raw = (self.field.value or "").strip()
        if not raw.isdigit() or not 0 <= int(raw) <= 99:
            return await _iw(
                interaction, await tr("cogs.vm.interface.limit_invalid", locale=locale)
            )

        limit = int(raw)
        await channel.edit(
            user_limit=limit,
            reason=f"VoiceMaster: {self.member} set the user limit",
        )
        await _log(interaction.client, interaction, "limit", str(limit))

        if limit == 0:
            return await _ia(
                interaction, await tr("cogs.vm.interface.limit_removed", locale=locale)
            )
        return await _ia(
            interaction,
            await tr("cogs.vm.interface.limit_set", locale=locale, limit=f"`{limit}`"),
        )


class PermitUserSelect(UserSelect):
    def __init__(self):
        super().__init__(
            placeholder="Selected user will be allowed to join",
            min_values=1,
            max_values=1,
        )


async def _submit_permit(
    interaction: Interaction, member: Member, component: UserSelect
) -> WebhookMessage:
    await interaction.response.defer(ephemeral=True)
    locale = await resolve_locale(
        interaction.client,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )
    channel = member.voice.channel if member.voice else None
    if not channel:
        return await _iw(interaction, await tr("cogs.vm.interface.not_in_voice", locale=locale))

    target = component.values[0]
    if target.bot or target.id == member.id:
        return await _iw(interaction, await tr("cogs.vm.interface.permit_invalid", locale=locale))

    try:
        await channel.set_permissions(
            target,
            connect=True,
            view_channel=True,
            reason=f"VoiceMaster: {member} permitted a member",
        )
    except Exception:
        return await _iw(interaction, await tr("cogs.vm.interface.permit_failed", locale=locale))

    await _log(interaction.client, interaction, "permit", str(target))
    return await _ia(
        interaction,
        await tr("cogs.vm.interface.permit_success", locale=locale, user=target.mention),
    )


class TransferSelect(UserSelect):
    def __init__(self):
        super().__init__(
            placeholder="Selected member will own the channel",
            min_values=1,
            max_values=1,
        )


async def _submit_transfer(
    interaction: Interaction, member: Member, component: UserSelect
) -> WebhookMessage:
    await interaction.response.defer(ephemeral=True)
    locale = await resolve_locale(
        interaction.client,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )
    channel = member.voice.channel if member.voice else None
    if not channel:
        return await _iw(interaction, await tr("cogs.vm.interface.not_in_voice", locale=locale))

    target = component.values[0]
    if target.bot or target.id == member.id or target not in channel.members:
        return await _iw(interaction, await tr("cogs.vm.interface.transfer_invalid", locale=locale))

    await interaction.client.db.execute(
        """UPDATE voicemaster.channels SET owner_id = $2, owner_left_at = NULL,
           claim_grace_until = NULL, claimed_by = NULL WHERE channel_id = $1""",
        channel.id,
        target.id,
    )
    await _log(interaction.client, interaction, "transferred", str(target))
    return await _ia(
        interaction,
        await tr("cogs.vm.interface.transfer_success", locale=locale, user=target.mention),
    )


async def _submit_bitrate(
    interaction: Interaction, member: Member, component: Select
) -> WebhookMessage:
    await interaction.response.defer(ephemeral=True)
    locale = await resolve_locale(
        interaction.client,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )
    channel = member.voice.channel if member.voice else None
    if not channel:
        return await _iw(interaction, await tr("cogs.vm.interface.not_in_voice", locale=locale))

    bitrate = int(component.values[0])
    try:
        await channel.edit(
            bitrate=bitrate * 1000,
            reason=f"VoiceMaster: {member} changed channel bitrate",
        )
    except Exception:
        return await _iw(interaction, await tr("cogs.vm.interface.bitrate_failed", locale=locale))

    await _log(interaction.client, interaction, "bitrate", f"{bitrate}kbps")
    return await _ia(
        interaction,
        await tr("cogs.vm.interface.bitrate_set", locale=locale, bitrate=f"`{bitrate}kbps`"),
    )


_LOG_LABELS = {
    "lock": "Locked the channel",
    "unlock": "Unlocked the channel",
    "ghost": "Hid the channel",
    "reveal": "Revealed the channel",
    "region": "Changed the region",
    "invite": "Invited a member",
    "permit": "Permitted a member",
    "waitingroom": "Created a waiting room",
    "waitingroom_removed": "Deleted the waiting room",
    "claim": "Claimed the channel",
    "unclaim": "Released ownership",
    "disconnect": "Disconnected members",
    "activity": "Started an activity",
    "limit": "Changed the user limit",
    "bitrate": "Changed the bitrate",
    "waiting_accepted": "Accepted a join request",
    "waiting_denied": "Denied a join request",
    "created": "Created the channel",
    "transferred": "Transferred ownership",
}


LOGS_PER_PAGE = 10
LOGS_MAX_PAGES = 10


def _paginator_emoji(attr: str, fallback: str):
    value = getattr(EMOJIS.PAGINATOR, attr, None)
    if isinstance(value, str) and value.startswith("<"):
        with suppress(Exception):
            return PartialEmoji.from_str(value)
    return value or fallback


class LogsPaginator(View):
    def __init__(self, member: Member, channel: VoiceChannel, rows, title: str):
        super().__init__(timeout=180)
        self.member: Member = member
        self.channel: VoiceChannel = channel
        self.rows = rows
        self.title: str = title
        self.page: int = 0
        self.pages: int = max(1, -(-len(rows) // LOGS_PER_PAGE))
        self.previous.emoji = _paginator_emoji("LEFT", "◀️")
        self.next.emoji = _paginator_emoji("RIGHT", "▶️")
        self._sync()

    def _sync(self) -> None:
        self.previous.disabled = self.page == 0
        self.next.disabled = self.page >= self.pages - 1

    def build_embed(self) -> Embed:
        offset = self.page * LOGS_PER_PAGE
        lines = []
        for index, row in enumerate(self.rows[offset : offset + LOGS_PER_PAGE], start=offset + 1):
            actor = self.channel.guild.get_member(row["user_id"])
            mention = actor.mention if actor else f"`{row['user_id']}`"
            label = _LOG_LABELS.get(row["action"], row["action"])
            detail = f" (`{row['detail']}`)" if row["detail"] else ""
            lines.append(
                f"`{index}.` {format_dt(row['created_at'], style='R')} — {mention} {label.lower()}{detail}"
            )

        embed = Embed(color=COLORS.NEUTRAL, title=self.title, description="\n".join(lines))
        embed.set_author(
            name=self.channel.name,
            icon_url=self.channel.guild.icon.url if self.channel.guild.icon else None,
        )
        embed.set_footer(text=f"Page {self.page + 1}/{self.pages} ({len(self.rows)} entries)")
        return embed

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.user.id != self.member.id:
            await _iw(interaction, "You can't navigate someone else's logs.")
            return False
        return True

    async def _turn(self, interaction: Interaction, step: int) -> None:
        self.page = max(0, min(self.pages - 1, self.page + step))
        self._sync()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @button(emoji="◀️", style=ButtonStyle.secondary)
    async def previous(self, interaction: Interaction, button: Button) -> None:
        await self._turn(interaction, -1)

    @button(emoji="▶️", style=ButtonStyle.secondary)
    async def next(self, interaction: Interaction, button: Button) -> None:
        await self._turn(interaction, 1)


async def _log(bot, interaction: Interaction, action: str, detail: str = None) -> None:
    channel = interaction.user.voice.channel if interaction.user.voice else None
    if not channel:
        return
    with suppress(Exception):
        await bot.db.execute(
            """INSERT INTO voicemaster.channel_logs (guild_id, channel_id, user_id, action, detail)
               VALUES ($1, $2, $3, $4, $5)""",
            interaction.guild.id,
            channel.id,
            interaction.user.id,
            action,
            detail,
        )


async def log_event(
    bot, guild_id: int, channel_id: int, user_id: int, action: str, detail: str = None
) -> None:
    with suppress(Exception):
        await bot.db.execute(
            """INSERT INTO voicemaster.channel_logs (guild_id, channel_id, user_id, action, detail)
               VALUES ($1, $2, $3, $4, $5)""",
            guild_id,
            channel_id,
            user_id,
            action,
            detail,
        )


async def _locale_for(bot, interaction: Interaction) -> str:
    return await resolve_locale(
        bot,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )


async def _h_lock(bot, interaction: Interaction) -> WebhookMessage:
    await interaction.user.voice.channel.set_permissions(
        interaction.guild.default_role,
        connect=False,
        reason=f"VoiceMaster: {interaction.user} locked voice channel",
    )
    await _log(bot, interaction, "lock")
    locale = await _locale_for(bot, interaction)
    return await _iw(
        interaction,
        await tr("cogs.vm.interface.channel_locked", locale=locale),
        emoji=EMOJIS.INTERFACE.LOCK,
    )


async def _h_unlock(bot, interaction: Interaction) -> WebhookMessage:
    await interaction.user.voice.channel.set_permissions(
        interaction.guild.default_role,
        connect=None,
        reason=f"VoiceMaster: {interaction.user} unlocked voice channel",
    )
    await _log(bot, interaction, "unlock")
    locale = await _locale_for(bot, interaction)
    return await _iw(
        interaction,
        await tr("cogs.vm.interface.channel_unlocked", locale=locale),
        emoji=EMOJIS.INTERFACE.UNLOCK,
    )


async def _h_ghost(bot, interaction: Interaction) -> WebhookMessage:
    await interaction.user.voice.channel.set_permissions(
        interaction.guild.default_role,
        view_channel=False,
        reason=f"VoiceMaster: {interaction.user} made voice channel hidden",
    )
    await _log(bot, interaction, "ghost")
    locale = await _locale_for(bot, interaction)
    return await _ia(interaction, await tr("cogs.vm.interface.channel_hidden", locale=locale))


async def _h_reveal(bot, interaction: Interaction) -> WebhookMessage:
    await interaction.user.voice.channel.set_permissions(
        interaction.guild.default_role,
        view_channel=None,
        reason=f"VoiceMaster: {interaction.user} revealed voice channel",
    )
    await _log(bot, interaction, "reveal")
    locale = await _locale_for(bot, interaction)
    return await _ia(interaction, await tr("cogs.vm.interface.channel_revealed", locale=locale))


async def _h_region(bot, interaction: Interaction) -> None:
    locale = await _locale_for(bot, interaction)
    return await interaction.response.send_modal(
        SelectModal(
            title="Channel Region",
            label=await tr("cogs.vm.interface.select_region", locale=locale),
            component=RegionSelection(interaction.user),
            handler=_submit_region,
            member=interaction.user,
        )
    )


async def _h_bitrate(bot, interaction: Interaction) -> None:
    locale = await _locale_for(bot, interaction)
    return await interaction.response.send_modal(
        SelectModal(
            title="Channel Bitrate",
            label=await tr("cogs.vm.interface.select_bitrate", locale=locale),
            component=BitrateSelection(interaction.user),
            handler=_submit_bitrate,
            member=interaction.user,
        )
    )


async def _h_invite(bot, interaction: Interaction) -> None:
    locale = await _locale_for(bot, interaction)
    return await interaction.response.send_modal(
        SelectModal(
            title="Invite A Member",
            label=await tr("cogs.vm.interface.select_invite", locale=locale),
            component=InviteUserSelect(interaction.user, interaction.user.voice.channel),
            handler=_submit_invite,
            member=interaction.user,
        )
    )


async def _h_permit(bot, interaction: Interaction) -> None:
    locale = await _locale_for(bot, interaction)
    return await interaction.response.send_modal(
        SelectModal(
            title="Permit A Member",
            label=await tr("cogs.vm.interface.select_permit", locale=locale),
            component=PermitUserSelect(),
            handler=_submit_permit,
            member=interaction.user,
        )
    )


async def _h_waiting_room(bot, interaction: Interaction) -> WebhookMessage:
    locale = await _locale_for(bot, interaction)
    channel = interaction.user.voice.channel
    existing = await bot.db.fetchval(
        """SELECT waiting_room_id FROM voicemaster.channels WHERE channel_id = $1""",
        channel.id,
    )
    if existing:
        room = interaction.guild.get_channel(existing)
        if room:
            with suppress(discord.HTTPException):
                await room.delete(
                    reason=f"VoiceMaster: {interaction.user} removed the waiting room"
                )
        await bot.db.execute(
            """UPDATE voicemaster.channels SET waiting_room_id = NULL WHERE channel_id = $1""",
            channel.id,
        )
        await _log(bot, interaction, "waitingroom_removed")
        return await _ia(interaction, await tr("cogs.vm.interface.waiting_deleted", locale=locale))

    name = (
        await tr(
            "cogs.vm.interface.waiting_name", locale=locale, user=interaction.user.display_name
        )
    )[:100]
    wr = await interaction.guild.create_voice_channel(
        name,
        category=channel.category,
        reason=f"VoiceMaster: {interaction.user} created a waiting room",
    )
    await bot.db.execute(
        """UPDATE voicemaster.channels SET waiting_room_id = $2 WHERE channel_id = $1""",
        channel.id,
        wr.id,
    )
    await _log(bot, interaction, "waitingroom")
    return await _ia(interaction, await tr("cogs.vm.interface.waiting_created", locale=locale))


async def _h_claim(bot, interaction: Interaction) -> WebhookMessage:
    locale = await _locale_for(bot, interaction)
    channel = interaction.user.voice.channel
    owner_id = await bot.db.fetchval(
        "SELECT owner_id FROM voicemaster.channels WHERE channel_id = $1", channel.id
    )

    if interaction.user.id == owner_id:
        await bot.db.execute(
            """UPDATE voicemaster.channels 
               SET owner_id = 0, owner_left_at = NOW() - INTERVAL '60 seconds' 
               WHERE channel_id = $1""",
            channel.id,
        )
        await _log(bot, interaction, "unclaim")
        return await _ia(interaction, await tr("cogs.vm.interface.unclaimed", locale=locale))

    row = await bot.db.fetchrow(
        """SELECT claim_grace_until, claimed_by FROM voicemaster.channels WHERE channel_id = $1""",
        channel.id,
    )
    if (
        row
        and row["claim_grace_until"]
        and row["claimed_by"]
        and row["claimed_by"] != interaction.user.id
        and (row["claim_grace_until"] - utcnow()).total_seconds() > 0
    ):
        return await _iw(interaction, await tr("cogs.vm.interface.claim_taken", locale=locale))

    await bot.db.execute(
        """UPDATE voicemaster.channels
           SET claim_grace_until = NOW() + INTERVAL '15 seconds', claimed_by = $2
           WHERE channel_id = $1""",
        channel.id,
        interaction.user.id,
    )
    await _log(bot, interaction, "claim")
    return await _in(
        interaction,
        await tr("cogs.vm.interface.claim_pending", locale=locale),
        emoji=EMOJIS.INTERFACE.CLAIM,
    )


async def _h_disconnect(bot, interaction: Interaction) -> None:
    locale = await _locale_for(bot, interaction)
    return await interaction.response.send_modal(
        SelectModal(
            title="Disconnect Members",
            label=await tr("cogs.vm.interface.select_disconnect", locale=locale),
            component=DisconnectMembers(interaction.user),
            handler=_submit_disconnect,
            member=interaction.user,
        )
    )


async def _h_activity(bot, interaction: Interaction) -> None:
    locale = await _locale_for(bot, interaction)
    return await interaction.response.send_modal(
        SelectModal(
            title="Start An Activity",
            label=await tr("cogs.vm.interface.select_activity", locale=locale),
            component=ActivitySelection(interaction.user),
            handler=_submit_activity,
            member=interaction.user,
        )
    )


async def _h_information(bot, interaction: Interaction) -> WebhookMessage:
    with suppress(InteractionResponded):
        await interaction.response.defer(ephemeral=True)

    locale = await _locale_for(bot, interaction)
    channel = interaction.user.voice.channel

    embed = Embed(
        color=COLORS.NEUTRAL,
        title=channel.name,
        description=(
            f"**Owner:** {interaction.user} (`{interaction.user.id}`)"
            + "\n**Locked:** "
            + (
                EMOJIS.CONTEXT.APPROVE
                if channel.permissions_for(interaction.guild.default_role).connect is False
                else EMOJIS.CONTEXT.DENY
            )
            + "\n**Created:** "
            + format_dt(channel.created_at, style="R")
            + f"\n**Bitrate:** {int(channel.bitrate / 1000)}kbps"
            + f"\n**Connected:** `{len(channel.members)}`"
            + (f"/`{channel.user_limit}`" if channel.user_limit else "")
        ),
    )
    embed.set_author(
        name=interaction.user.display_name,
        icon_url=interaction.user.display_avatar,
    )

    if roles_permitted := [
        target
        for target, overwrite in channel.overwrites.items()
        if overwrite.connect is True and isinstance(target, Role)
    ]:
        embed.add_field(
            name=await tr("cogs.vm.interface.role_permitted", locale=locale),
            value=", ".join(role.mention for role in roles_permitted),
            inline=False,
        )

    if members_permitted := [
        target
        for target, overwrite in channel.overwrites.items()
        if overwrite.connect is True and isinstance(target, Member) and target != interaction.user
    ]:
        embed.add_field(
            name=await tr("cogs.vm.interface.member_permitted", locale=locale),
            value=", ".join(member.mention for member in members_permitted),
            inline=False,
        )

    return await interaction.followup.send(embed=embed, ephemeral=True)


async def _h_logs(bot, interaction: Interaction) -> WebhookMessage:
    with suppress(InteractionResponded):
        await interaction.response.defer(ephemeral=True)

    locale = await _locale_for(bot, interaction)
    channel = interaction.user.voice.channel
    rows = await bot.db.fetch(
        """SELECT user_id, action, detail, created_at FROM voicemaster.channel_logs
           WHERE channel_id = $1 ORDER BY created_at DESC LIMIT $2""",
        channel.id,
        LOGS_PER_PAGE * LOGS_MAX_PAGES,
    )
    if not rows:
        return await _iw(interaction, await tr("cogs.vm.interface.logs_empty", locale=locale))

    view = LogsPaginator(
        interaction.user, channel, rows, await tr("cogs.vm.interface.logs_title", locale=locale)
    )
    return await interaction.followup.send(embed=view.build_embed(), view=view, ephemeral=True)


async def _h_limit(bot, interaction: Interaction) -> None:
    locale = await _locale_for(bot, interaction)
    return await interaction.response.send_modal(
        LimitModal(
            interaction.user,
            await tr("cogs.vm.interface.limit_prompt", locale=locale),
            interaction.user.voice.channel.user_limit or 0,
        )
    )


async def _h_transfer(bot, interaction: Interaction) -> None:
    locale = await _locale_for(bot, interaction)
    return await interaction.response.send_modal(
        SelectModal(
            title="Transfer Ownership",
            label=await tr("cogs.vm.interface.select_transfer", locale=locale),
            component=TransferSelect(),
            handler=_submit_transfer,
            member=interaction.user,
        )
    )


INTERFACE_BUTTONS = [
    ("lock", "lock", _h_lock),
    ("unlock", "unlock", _h_unlock),
    ("ghost", "ghost", _h_ghost),
    ("reveal", "unghost", _h_reveal),
    ("limit", "limit", _h_limit),
    ("bitrate", "bitrate", _h_bitrate),
    ("region", "region", _h_region),
    ("activity", "activity", _h_activity),
    ("permit", "permit", _h_permit),
    ("invite", "invite", _h_invite),
    ("disconnect", "kick", _h_disconnect),
    ("waitingroom", "waiting", _h_waiting_room),
    ("claim", "claim", _h_claim),
    ("transfer", "owner", _h_transfer),
    ("information", "info", _h_information),
    ("logs", "logs", _h_logs),
]

INTERFACE_BUTTON_HANDLERS = {action: handler for action, _, handler in INTERFACE_BUTTONS}

INTERFACE_BUTTONS_PER_ROW = 4

INTERFACE_ROWS = [
    INTERFACE_BUTTONS[i : i + INTERFACE_BUTTONS_PER_ROW]
    for i in range(0, len(INTERFACE_BUTTONS), INTERFACE_BUTTONS_PER_ROW)
]

INTERFACE_TITLE = "voicemaster"
INTERFACE_DESCRIPTION = "manage your voice channel with the buttons below."
INTERFACE_ACCENT = None

INTERFACE_ACTION_NAMES = {
    "lock": "Lock",
    "unlock": "Unlock",
    "ghost": "Hide",
    "reveal": "Reveal",
    "limit": "User Limit",
    "bitrate": "Bitrate",
    "region": "Region",
    "activity": "Activity",
    "permit": "Permit",
    "invite": "Invite",
    "disconnect": "Disconnect",
    "waitingroom": "Waiting Room",
    "claim": "Claim",
    "transfer": "Transfer Ownership",
    "information": "Information",
    "logs": "Logs",
}


def interface_emoji(action: str) -> str:
    resolved = InterfaceEmoji.resolve(f"voicemaster:{action}")
    return str(resolved) if resolved else ""


def interface_action_catalog() -> list:
    return [
        {
            "id": action,
            "name": INTERFACE_ACTION_NAMES.get(action, label.title()),
            "emoji": interface_emoji(action),
        }
        for action, label, _ in INTERFACE_BUTTONS
    ]


def interface_default_layout(bot=None) -> dict:
    components = [
        {
            "type": "text",
            "content": f"### {INTERFACE_TITLE}\n{INTERFACE_DESCRIPTION}",
            "thumbnail": "",
        },
        {"type": "separator", "divider": True},
    ]

    for row, entries in enumerate(INTERFACE_ROWS):
        for action, label, _ in entries:
            components.append(
                {
                    "type": "button",
                    "action": action,
                    "style": int(ButtonStyle.secondary.value),
                    "label": label,
                    "emoji": interface_emoji(action),
                    "row": row,
                }
            )

    return {
        "color": f"#{INTERFACE_ACCENT:06x}" if INTERFACE_ACCENT is not None else "",
        "components": components,
    }


class InterfaceButton(Button):
    def __init__(self, bot: Slug, action: str, label: str, handler, row: int = None):
        custom_id = f"voicemaster:{action}"
        super().__init__(
            style=ButtonStyle.secondary,
            label=label,
            emoji=InterfaceEmoji.resolve(custom_id),
            custom_id=custom_id,
            row=row,
        )
        self.bot: Slug = bot
        self.handler = handler

    async def callback(self, interaction: Interaction) -> WebhookMessage:
        return await self.handler(self.bot, interaction)


class InterfaceChecks:
    bot: Slug

    async def interaction_check(self, interaction: Interaction) -> bool:
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if not interaction.user.voice:
            await _iw(
                interaction,
                await tr("cogs.vm.interface.not_in_voice", locale=locale),
            )
            return False

        if not (
            owner_id := await self.bot.db.fetchval(
                """SELECT owner_id FROM voicemaster.channels WHERE channel_id = $1""",
                interaction.user.voice.channel.id,
            )
        ):
            await _iw(
                interaction,
                await tr("cogs.vm.interface.not_in_vm_channel", locale=locale),
            )
            return False

        custom_id = interaction.data.get("custom_id")

        if custom_id in ("voicemaster:information", "voicemaster:logs"):
            return True

        if custom_id == "voicemaster:claim":
            if interaction.user.id == owner_id:
                return True

            if owner_id in (member.id for member in interaction.user.voice.channel.members):
                await _iw(
                    interaction,
                    await tr("cogs.vm.interface.owner_still_active", locale=locale),
                )
                return False

            left_at = await self.bot.db.fetchval(
                """SELECT owner_left_at FROM voicemaster.channels WHERE channel_id = $1""",
                interaction.user.voice.channel.id,
            )
            if not left_at:
                await _iw(
                    interaction,
                    await tr("cogs.vm.interface.owner_still_active", locale=locale),
                )
                return False

            remaining = 60 - (utcnow() - left_at).total_seconds()
            if remaining > 0:
                await _iw(
                    interaction,
                    await tr(
                        "cogs.vm.interface.claim_wait",
                        locale=locale,
                        seconds=f"**{int(remaining) + 1}s**",
                    ),
                )
                return False

            return True

        if interaction.user.id != owner_id:
            await _iw(
                interaction,
                await tr("cogs.vm.interface.no_ownership", locale=locale),
            )
            return False

        return True


class Interface(InterfaceChecks, LayoutView):
    def __init__(self, bot: Slug):
        self.bot: Slug = bot
        super().__init__(timeout=None)

        container = Container()
        container.add_item(TextDisplay(f"### {INTERFACE_TITLE}\n{INTERFACE_DESCRIPTION}"))
        container.add_item(Separator())

        for entries in INTERFACE_ROWS:
            row = ActionRow()
            for action, label, handler in entries:
                row.add_item(InterfaceButton(bot, action, label, handler))
            container.add_item(row)

        self.add_item(container)


class InterfaceButtons(InterfaceChecks, View):
    def __init__(self, bot: Slug):
        self.bot: Slug = bot
        super().__init__(timeout=None)

        for index, entries in enumerate(INTERFACE_ROWS):
            for action, label, handler in entries:
                self.add_item(InterfaceButton(bot, action, label, handler, row=index))
