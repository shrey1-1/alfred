# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin
from bot.slug.compat import tr, resolve_locale
from cogs.economy.modules.profile.helpers import (
    do_buy_investment,
    do_claim_investment,
    do_withdraw_investment,
    fetch_active_investments,
    format_offer_line,
    format_position_block,
    per_hour_str,
)
from cogs.economy.modules.earn.achievements import check_balance_milestones


def _bar(
    current: int,
    total: int,
    length: int = 14,
) -> str:
    if total <= 0:
        return "█" * length
    pct = current / total
    if pct < 0:
        pct = 0
    if pct > 1:
        pct = 1
    fill = int(length * pct)
    return "█" * fill + "░" * (length - fill)


async def _resolve_user(
    bot,
    guild,
    user_id: int,
):
    if guild is not None:
        m = guild.get_member(user_id)
        if m is not None:
            return m
    u = bot.get_user(user_id)
    if u is None:
        try:
            u = await bot.fetch_user(user_id)
        except Exception:
            return None
    return u


def _hms(seconds: int) -> str:
    if seconds < 0:
        seconds = 0
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"


def _lab_rate(
    ampoules: int,
    level: int,
    *,
    boost: float = 1.0,
) -> int:
    capped_ampoules = min(ampoules, _lab_max_ampoules(level))
    exponent = LAB_CONFIG.get("level_exponent", 1.5)
    level_factor = max(1, level) ** exponent
    base = LAB_CONFIG.get("base_boost", 1.35)
    multiplier = base * boost
    return int(capped_ampoules * level_factor * LAB_CONFIG["earnings_per_ampoule"] * multiplier)


async def _user_lab_boost(bot, user_id: int) -> float:
    """Apex users get +45% lab earnings over the baseline multiplier."""
    try:
        from bot.slug.compat import get_user_tier, TIER_APEX

        tier = await get_user_tier(bot, user_id)
        return 1.45 if tier == TIER_APEX else 1.0
    except Exception:
        return 1.0


def _lab_max_ampoules(level: int) -> int:
    max_per_level = LAB_CONFIG.get("max_ampoules_per_level", 100)
    return max(1, level) * max_per_level


class _AdminNumericModal(ui.Modal):
    def __init__(
        self,
        view_ref,
        title: str,
        field: str,
        current,
        helptext: str,
    ):
        super().__init__(title=title)
        self.view_ref = view_ref
        self.field = field
        default = "" if current is None else str(current)
        self.input = ui.TextInput(
            label=helptext,
            default=default[:200],
            required=False,
            max_length=200,
        )
        self.add_item(self.input)

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ):
        raw = self.input.value.strip()
        await self.view_ref.apply_numeric(interaction, self.field, raw)


_ADMIN_PAGES = [
    {
        "key": "channel",
        "title": "Channel restriction",
        "title_key": "cogs.eco.admin.channel_title",
        "blurb": (
            "Pick the only channel where economy commands work in this server. "
            "Pick **none** to allow every channel."
        ),
        "blurb_key": "cogs.eco.admin.channel_blurb",
    },
]


class AdminPanelView(ui.LayoutView):
    def __init__(
        self,
        ctx: Context,
        settings: dict,
    ):
        super().__init__(timeout=300)
        self.ctx = ctx
        self.bot = ctx.bot
        self.settings = settings
        self.index = 0
        self.message: Optional[discord.Message] = None

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message(
                await self.ctx.tr("cogs.eco.admin.not_yours"),
                ephemeral=True,
            )
            return False
        return True

    @property
    def total_pages(self) -> int:
        return len(_ADMIN_PAGES)

    async def build(self):
        self.clear_items()
        page = _ADMIN_PAGES[self.index]
        page_title = await self.ctx.tr(page["title_key"]) if "title_key" in page else page["title"]
        page_blurb = await self.ctx.tr(page["blurb_key"]) if "blurb_key" in page else page["blurb"]
        items: list = []
        items.append(
            ui.TextDisplay(
                await self.ctx.tr(
                    "cogs.eco.admin.header",
                    page_num=self.index + 1,
                    total_pages=self.total_pages,
                    page_title=page_title,
                )
            )
        )
        items.append(ui.Separator())
        items.append(ui.TextDisplay(f"### {page_title}\n-# {page_blurb}"))
        items.append(ui.Separator())

        for item in await self._page_body(page["key"]):
            items.append(item)

        items.append(ui.Separator())
        items.append(self._nav_row())

        self.add_item(ui.Container(*items, accent_colour=COLORS.NEUTRAL))

    async def _page_body(
        self,
        key: str,
    ) -> list:
        if key == "channel":
            return await self._page_channel()
        if key == "booster":
            return await self._page_booster()
        if key == "pray":
            return await self._page_pray()
        if key == "rep":
            return await self._page_rep()
        if key == "status":
            return await self._page_status()
        return []

    async def _page_channel(self) -> list:
        s = self.settings
        cur = s.get("economy_channel")
        if cur:
            line = f"**Currently:** <#{cur}>"
        else:
            line = await self.ctx.tr("cogs.eco.admin.channel_current_none")

        select = ui.ChannelSelect(
            placeholder=await self.ctx.tr("cogs.eco.admin.channel_placeholder"),
            channel_types=[discord.ChannelType.text],
            min_values=1,
            max_values=1,
        )

        async def _picked(interaction: discord.Interaction):
            chan = select.values[0]
            await self._save({"economy_channel": chan.id})
            await interaction.response.edit_message(view=self)

        select.callback = _picked

        clear_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.admin.clear_button"),
            style=ButtonStyle.danger,
        )

        async def _clear(interaction: discord.Interaction):
            await self._save({"economy_channel": None})
            await interaction.response.edit_message(view=self)

        clear_btn.callback = _clear

        return [
            ui.TextDisplay(line),
            ui.ActionRow(select),
            ui.ActionRow(clear_btn),
        ]

    async def _page_booster(self) -> list:
        s = self.settings
        role = s.get("booster_role")
        multi = float(s.get("booster_multi", 1.25))
        bonus_pct = (multi - 1.0) * 100
        if role:
            role_str = f"<@&{role}>"
        else:
            role_str = await self.ctx.tr("cogs.eco.admin.booster_none")
        line = f"**Role:** {role_str}\n**Multiplier:** {multi:.2f}× (= +{bonus_pct:.0f}% earn)"

        select = ui.RoleSelect(
            placeholder=await self.ctx.tr("cogs.eco.admin.booster_select"),
            min_values=1,
            max_values=1,
        )

        async def _picked(interaction: discord.Interaction):
            r = select.values[0]
            await self._save({"booster_role": r.id})
            await interaction.response.edit_message(view=self)

        select.callback = _picked

        clear_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.admin.clear_role"),
            style=ButtonStyle.danger,
        )

        async def _clear(interaction: discord.Interaction):
            await self._save({"booster_role": None})
            await interaction.response.edit_message(view=self)

        clear_btn.callback = _clear

        multi_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.admin.set_multi"),
            style=ButtonStyle.primary,
        )
        multi_help = await self.ctx.tr("cogs.eco.admin.multi_help")
        multi_title = await self.ctx.tr("cogs.eco.admin.booster_multi_modal_title")

        async def _multi(interaction: discord.Interaction):
            await interaction.response.send_modal(
                _AdminNumericModal(
                    self,
                    title=multi_title,
                    field="booster_multi",
                    current=multi,
                    helptext=multi_help,
                )
            )

        multi_btn.callback = _multi

        return [
            ui.TextDisplay(line),
            ui.ActionRow(select),
            ui.ActionRow(clear_btn, multi_btn),
        ]

    async def _page_pray(self) -> list:
        s = self.settings
        step_pct = float(s.get("pray_buff_pct", 0.05)) * 100
        cap_pct = float(s.get("pray_buff_cap", 0.35)) * 100
        self_pct = float(s.get("pray_self_factor", 0.5)) * 100
        dur = _hms(int(s.get("pray_duration", 3600)))
        line = (
            f"**Step / streak:** +{step_pct:.0f}%\n"
            f"**Max blessing:** +{cap_pct:.0f}%\n"
            f"**Self-pray factor:** {self_pct:.0f}%\n"
            f"**Duration:** {dur}"
        )

        step_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.admin.pray_step_button"), style=ButtonStyle.primary
        )
        step_help = await self.ctx.tr("cogs.eco.admin.pray_step_help")
        step_title = await self.ctx.tr("cogs.eco.admin.pray_step_modal_title")

        async def _step(interaction: discord.Interaction):
            await interaction.response.send_modal(
                _AdminNumericModal(
                    self,
                    title=step_title,
                    field="pray_buff_pct",
                    current=s.get("pray_buff_pct", 0.05),
                    helptext=step_help,
                )
            )

        step_btn.callback = _step

        cap_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.admin.pray_cap_button"), style=ButtonStyle.primary
        )
        cap_help = await self.ctx.tr("cogs.eco.admin.pray_cap_help")
        cap_title = await self.ctx.tr("cogs.eco.admin.pray_cap_modal_title")

        async def _cap(interaction: discord.Interaction):
            await interaction.response.send_modal(
                _AdminNumericModal(
                    self,
                    title=cap_title,
                    field="pray_buff_cap",
                    current=s.get("pray_buff_cap", 0.35),
                    helptext=cap_help,
                )
            )

        cap_btn.callback = _cap

        self_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.admin.pray_self_button"), style=ButtonStyle.primary
        )
        self_help = await self.ctx.tr("cogs.eco.admin.pray_self_help")
        self_title = await self.ctx.tr("cogs.eco.admin.pray_self_modal_title")

        async def _self(interaction: discord.Interaction):
            await interaction.response.send_modal(
                _AdminNumericModal(
                    self,
                    title=self_title,
                    field="pray_self_factor",
                    current=s.get("pray_self_factor", 0.5),
                    helptext=self_help,
                )
            )

        self_btn.callback = _self

        dur_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.admin.pray_duration_button"),
            style=ButtonStyle.primary,
        )
        dur_help = await self.ctx.tr("cogs.eco.admin.pray_duration_help")
        dur_title = await self.ctx.tr("cogs.eco.admin.pray_duration_modal_title")

        async def _dur(interaction: discord.Interaction):
            await interaction.response.send_modal(
                _AdminNumericModal(
                    self,
                    title=dur_title,
                    field="pray_duration",
                    current=s.get("pray_duration", 3600),
                    helptext=dur_help,
                )
            )

        dur_btn.callback = _dur

        return [
            ui.TextDisplay(line),
            ui.ActionRow(step_btn, cap_btn, self_btn, dur_btn),
        ]

    async def _page_rep(self) -> list:
        s = self.settings
        xp = int(s.get("rep_xp", 50))
        cash = int(s.get("rep_cash", 250))
        line = f"**XP per rep:** +{xp}\n**Cash per rep:** +${cash:,}"

        xp_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.admin.rep_xp_button"), style=ButtonStyle.primary
        )
        xp_help = await self.ctx.tr("cogs.eco.admin.rep_xp_help")
        xp_title = await self.ctx.tr("cogs.eco.admin.rep_xp_modal_title")

        async def _xp(interaction: discord.Interaction):
            await interaction.response.send_modal(
                _AdminNumericModal(
                    self,
                    title=xp_title,
                    field="rep_xp",
                    current=xp,
                    helptext=xp_help,
                )
            )

        xp_btn.callback = _xp

        cash_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.admin.rep_cash_button"), style=ButtonStyle.primary
        )
        cash_help = await self.ctx.tr("cogs.eco.admin.rep_cash_help")
        cash_title = await self.ctx.tr("cogs.eco.admin.rep_cash_modal_title")

        async def _cash(interaction: discord.Interaction):
            await interaction.response.send_modal(
                _AdminNumericModal(
                    self,
                    title=cash_title,
                    field="rep_cash",
                    current=cash,
                    helptext=cash_help,
                )
            )

        cash_btn.callback = _cash

        return [
            ui.TextDisplay(line),
            ui.ActionRow(xp_btn, cash_btn),
        ]

    async def _page_status(self) -> list:
        s = self.settings
        on = bool(s.get("enabled", True))
        icon = EMOJIS.CONTEXT.APPROVE if on else EMOJIS.CONTEXT.DENY
        line = f"**Status:** {icon}"

        toggle_btn = ui.Button(
            label=await self.ctx.tr(
                "cogs.eco.admin.disable_button" if on else "cogs.eco.admin.enable_button"
            ),
            style=ButtonStyle.danger if on else ButtonStyle.success,
        )

        async def _toggle(interaction: discord.Interaction):
            await self._save({"enabled": not on})
            await interaction.response.edit_message(view=self)

        toggle_btn.callback = _toggle

        reset_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.admin.reset_button"),
            style=ButtonStyle.secondary,
        )

        async def _reset(interaction: discord.Interaction):
            await self.bot.db.execute(
                "DELETE FROM economy.guild_settings WHERE guild_id = $1",
                self.ctx.guild.id,
            )
            self.settings = dict(GUILD_SETTINGS_DEFAULTS)
            await self.build()
            await interaction.response.edit_message(view=self)

        reset_btn.callback = _reset

        return [
            ui.TextDisplay(line),
            ui.ActionRow(toggle_btn, reset_btn),
        ]

    def _nav_row(self) -> ui.ActionRow:
        prev_btn = ui.Button(
            emoji=EMOJIS.PAGINATOR.LEFT or "⬅",
            style=ButtonStyle.secondary,
            disabled=self.index == 0,
        )

        async def _prev(interaction: discord.Interaction):
            self.index = max(0, self.index - 1)
            await self.build()
            await interaction.response.edit_message(view=self)

        prev_btn.callback = _prev

        page_btn = ui.Button(
            label=f"{self.index + 1}/{self.total_pages}",
            style=ButtonStyle.secondary,
            disabled=True,
        )

        next_btn = ui.Button(
            emoji=EMOJIS.PAGINATOR.RIGHT or "➡",
            style=ButtonStyle.secondary,
            disabled=self.index >= self.total_pages - 1,
        )

        async def _next(interaction: discord.Interaction):
            self.index = min(self.total_pages - 1, self.index + 1)
            await self.build()
            await interaction.response.edit_message(view=self)

        next_btn.callback = _next

        close_btn = ui.Button(
            emoji=EMOJIS.PAGINATOR.DENY or "⏹",
            style=ButtonStyle.secondary,
        )

        async def _close(interaction: discord.Interaction):
            await interaction.response.defer()
            try:
                if self.message:
                    await self.message.delete()
            except Exception:
                pass
            self.stop()

        close_btn.callback = _close

        return ui.ActionRow(prev_btn, page_btn, next_btn, close_btn)

    async def _save(
        self,
        kwargs: dict,
    ) -> None:
        await upsert_guild_settings(self.bot.db, self.ctx.guild.id, **kwargs)
        for k, v in kwargs.items():
            self.settings[k] = v
        await self.build()

    async def apply_numeric(
        self,
        interaction: discord.Interaction,
        field: str,
        raw: str,
    ):
        try:
            if field == "booster_multi":
                v = max(1.0, min(1.5, float(raw or "1.25")))
            elif field == "pray_buff_pct":
                v = max(0.0, min(0.1, float(raw or "0.05")))
            elif field == "pray_buff_cap":
                v = max(0.0, min(0.5, float(raw or "0.35")))
            elif field == "pray_self_factor":
                v = max(0.0, min(1.0, float(raw or "0.5")))
            elif field == "pray_duration":
                v = max(60, min(14400, int(raw or "3600")))
            elif field == "rep_xp":
                v = max(0, min(500, int(raw or "50")))
            elif field == "rep_cash":
                v = max(0, min(5000, int(raw or "250")))
            else:
                return
        except Exception as e:
            return await interaction.response.send_message(
                await self.ctx.tr("cogs.eco.admin.parse_error", error=str(e)),
                ephemeral=True,
            )
        await self._save({field: v})
        await interaction.response.edit_message(view=self)


class ProfileView(ui.LayoutView):
    def __init__(
        self,
        ctx: Context,
        target,
        bundle: dict,
    ):
        super().__init__(timeout=120)
        self.ctx = ctx
        self.target = target
        self.bundle = bundle
        self.message: Optional[discord.Message] = None

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        return interaction.user.id == self.ctx.author.id

    async def build(self):
        self.clear_items()
        b = self.bundle
        E = EMOJIS.ECONOMY
        net = b["wallet"] + b["bank"]
        avatar_url = str(self.target.display_avatar.url)

        selected_key = b.get("selected_title")
        primary_title = None
        if selected_key:
            primary_title = next((t for t in b["titles"] if t["key"] == selected_key), None)
        if primary_title is None and b["titles"]:
            primary_title = b["titles"][0]
        if primary_title:
            title_line = f"### {primary_title['emoji']} {primary_title['name']}"
        else:
            title_line = f"### {await self.ctx.tr('cogs.eco.profile.no_title')}"

        opened_str = "—"
        if b["career"] and b["career"].get("opened"):
            opened_str = f"<t:{int(b['career']['opened'].timestamp())}:D>"

        header_text = await self.ctx.tr(
            "cogs.eco.profile.header",
            name=self.target.display_name,
            title_line=title_line,
            opened=opened_str,
            net_worth=f"{net:,}",
        )
        header_section = ui.Section(
            ui.TextDisplay(header_text),
            accessory=ui.Thumbnail(media=discord.UnfurledMediaItem(url=avatar_url)),
        )

        bar = make_progress_bar(
            b["xp_curr_progress"] / b["xp_needed"] if b["xp_needed"] > 0 else 0,
            length=10,
        )
        level_block = (
            f"### Level {b['level']}\n{bar} **{b['xp_curr_progress']:,} / {b['xp_needed']:,} XP**"
        )

        wealth_block = (
            f"### Wealth\n"
            f"{E.CASH} Wallet — **${b['wallet']:,}**\n"
            f"{E.CC} Card — **${b['bank']:,}** / **${b['bank_max']:,}**"
        )

        activity_block = (
            f"### Activity\n"
            f"{E.WORK} Job — {b['job_str']}\n"
            f"{E.DAILY} Daily streak — **{b['daily_streak']}**\n"
            f"{E.GIFT} Inventory — **{b['inv_count']}** item{'s' if b['inv_count'] != 1 else ''}"
        )

        social_block = (
            f"### Social\n"
            f"{E.SHARE} Reps received — **{b['rep_count']}**\n"
            f"{E.SHIELD} Pray streak — **{b['pray_streak']}**\n"
            f"{E.BUSINESS} Businesses — **{b['biz_owned']}**"
        )

        items: list = [
            header_section,
            ui.Separator(),
            ui.TextDisplay(level_block),
            ui.Separator(),
            ui.TextDisplay(wealth_block),
            ui.Separator(),
            ui.TextDisplay(activity_block),
            ui.Separator(),
            ui.TextDisplay(social_block),
        ]

        if b["blessing"]:
            bl = b["blessing"]
            if bl.get("granted_by"):
                granter = f"<@{bl['granted_by']}>"
            else:
                granter = await self.ctx.tr("cogs.eco.profile.anonymous_granter")
            multi_pct = f"{float(bl['multiplier']) * 100:.0f}%"
            expires_unix = int(bl["expires_at"].timestamp())
            items.append(ui.Separator())
            items.append(
                ui.TextDisplay(
                    await self.ctx.tr(
                        "cogs.eco.profile.blessing_block",
                        granter=granter,
                        pct=multi_pct,
                        expires=expires_unix,
                    )
                )
            )

        if b["titles"] and len(b["titles"]) > 1:
            others = " · ".join(f"{t['emoji']} {t['name']}" for t in b["titles"][1:])
            items.append(ui.Separator())
            items.append(
                ui.TextDisplay(
                    await self.ctx.tr(
                        "cogs.eco.profile.titles_block",
                        titles_list=others,
                    )
                )
            )

        if b["career"]:
            c = b["career"]
            items.append(ui.Separator())
            items.append(
                ui.TextDisplay(
                    await self.ctx.tr(
                        "cogs.eco.profile.career_block",
                        biggest_win=f"{c['biggest_win']:,}",
                        total_earned=f"{c['total_earned']:,}",
                    )
                )
            )

        self.add_item(ui.Container(*items, accent_colour=COLORS.NEUTRAL))


def _make_nav_button(
    label_or_emoji,
    *,
    disabled: bool,
    on_click,
) -> ui.Button:
    b = ui.Button(style=ButtonStyle.secondary, disabled=disabled)
    if isinstance(label_or_emoji, str) and (
        label_or_emoji.startswith("<:")
        or label_or_emoji.startswith("<a:")
        or (
            len(label_or_emoji) <= 4
            and not label_or_emoji.isdigit()
            and not any(c.isalnum() for c in label_or_emoji)
        )
    ):
        b.emoji = label_or_emoji
    else:
        b.label = str(label_or_emoji)
    if on_click is None:

        async def _noop(interaction: discord.Interaction):
            await interaction.response.defer()

        b.callback = _noop
    else:
        b.callback = on_click
    return b


async def _safe_view_edit(interaction: discord.Interaction, view: ui.LayoutView) -> None:
    try:
        if interaction.response.is_done():
            await interaction.edit_original_response(view=view)
        else:
            await interaction.response.edit_message(view=view)
    except discord.NotFound:
        pass


class OffersView(ui.LayoutView):
    def __init__(
        self,
        ctx: Context,
        available: list,
        hot_pick_key: Optional[str],
    ):
        super().__init__(timeout=180)
        self.ctx = ctx
        self.available = available
        self.hot_pick_key = hot_pick_key
        self.message: Optional[discord.Message] = None
        self.build()

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        return interaction.user.id == self.ctx.author.id

    def build(self):
        self.clear_items()
        items: list = []
        items.append(
            ui.TextDisplay(
                "## Investment offers\n"
                f"-# Buy with `{self.ctx.prefix}invest buy (key)` · view your positions with `{self.ctx.prefix}invest info`."
            )
        )
        items.append(ui.Separator())

        if not self.available:
            items.append(ui.TextDisplay("*No offers available right now.*"))
        else:
            lines = []
            for key, data in self.available:
                lines.append(
                    format_offer_line(
                        key,
                        data,
                        hot=key == self.hot_pick_key,
                    )
                )
            items.append(ui.TextDisplay("\n\n".join(lines)))

        self.add_item(ui.Container(*items, accent_colour=COLORS.NEUTRAL))


class ActiveInvestmentsView(ui.LayoutView):
    PER_PAGE = 3

    def __init__(
        self,
        cog,
        ctx: Context,
        active: list,
    ):
        super().__init__(timeout=180)
        self.cog = cog
        self.ctx = ctx
        self.active = active
        self.index = 0
        self.message: Optional[discord.Message] = None

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        return interaction.user.id == self.ctx.author.id

    @property
    def total_pages(self) -> int:
        return max(1, (len(self.active) + self.PER_PAGE - 1) // self.PER_PAGE)

    async def build(self):
        self.clear_items()
        items: list = []

        ready_count = sum(1 for inv in self.active if inv["end_time"] <= datetime.now(timezone.utc))
        items.append(
            ui.TextDisplay(
                f"## Your active investments\n"
                f"-# {len(self.active)} open · {ready_count} ready · `,invest collect` claims everything matured"
            )
        )
        items.append(ui.Separator())

        if not self.active:
            items.append(
                ui.TextDisplay("*No active positions — buy one with `,invest buy <key>`.*")
            )
            self.add_item(ui.Container(*items, accent_colour=COLORS.NEUTRAL))
            return

        start = self.index * self.PER_PAGE
        chunk = self.active[start : start + self.PER_PAGE]
        for i, inv in enumerate(chunk):
            items.append(ui.TextDisplay(format_position_block(inv)))
            is_ready = inv["end_time"] <= datetime.now(timezone.utc)
            claim_btn = ui.Button(
                label=f"Claim #{inv['id']}",
                style=ButtonStyle.secondary,
                emoji=EMOJIS.CONTEXT.APPROVE or "✅",
                disabled=not is_ready,
            )

            async def _claim(
                interaction: discord.Interaction,
                iid=inv["id"],
            ):
                await self.cog._do_claim_investment(interaction, iid, self)

            claim_btn.callback = _claim

            wd_btn = ui.Button(
                label=f"Withdraw #{inv['id']}",
                style=ButtonStyle.secondary,
                emoji=EMOJIS.CONTEXT.DENY or "❌",
                disabled=is_ready,
            )

            async def _withdraw(
                interaction: discord.Interaction,
                iid=inv["id"],
            ):
                await self.cog._do_withdraw_investment(interaction, iid, self)

            wd_btn.callback = _withdraw
            items.append(ui.ActionRow(claim_btn, wd_btn))
            if i < len(chunk) - 1:
                items.append(ui.Separator())

        if self.total_pages > 1:
            items.append(ui.Separator())

            async def _prev(interaction: discord.Interaction):
                self.index = max(0, self.index - 1)
                await self.build()
                await interaction.response.edit_message(view=self)

            async def _next(interaction: discord.Interaction):
                self.index = min(self.total_pages - 1, self.index + 1)
                await self.build()
                await interaction.response.edit_message(view=self)

            items.append(
                ui.ActionRow(
                    _make_nav_button(
                        EMOJIS.PAGINATOR.LEFT or "⬅",
                        disabled=self.index == 0,
                        on_click=_prev,
                    ),
                    _make_nav_button(
                        f"{self.index + 1}/{self.total_pages}",
                        disabled=True,
                        on_click=None,
                    ),
                    _make_nav_button(
                        EMOJIS.PAGINATOR.RIGHT or "➡",
                        disabled=self.index >= self.total_pages - 1,
                        on_click=_next,
                    ),
                )
            )

        self.add_item(ui.Container(*items, accent_colour=COLORS.NEUTRAL))


class BusinessListView(ui.LayoutView):
    PER_PAGE = 6

    def __init__(
        self,
        cog,
        ctx: Context,
        owned_ids: set,
    ):
        super().__init__(timeout=180)
        self.cog = cog
        self.ctx = ctx
        self.bot = ctx.bot
        self.owned_ids = owned_ids
        self.entries = list(BUSINESSES.items())
        self.index = 0
        self.message: Optional[discord.Message] = None
        self.pending_key: Optional[str] = None
        self.pending_wallet: int = 0
        self.flash: Optional[str] = None

    @property
    def total_pages(self) -> int:
        return max(1, (len(self.entries) + self.PER_PAGE - 1) // self.PER_PAGE)

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        return interaction.user.id == self.ctx.author.id

    async def build(self):
        self.clear_items()
        if self.pending_key is not None:
            await self._build_confirm()
        else:
            await self._build_catalog()

    async def _build_catalog(self):
        start = self.index * self.PER_PAGE
        chunk = self.entries[start : start + self.PER_PAGE]

        items: list = []
        items.append(
            ui.TextDisplay(
                "## Businesses\n"
                "-# Pick from the dropdown to buy · upgrade · hire managers · stack synergies."
            )
        )
        items.append(ui.Separator())

        lines = []
        for key, data in chunk:
            owned_tag = " ✅" if key in self.owned_ids else ""
            lines.append(
                f"{data['emoji']} **{data['name']}**{owned_tag} — `{key}`\n"
                f"-# Cost **{fmt_short_money(data['cost'])}** · "
                f"earns **{fmt_short_money(data['earnings'])}/h**"
            )
        items.append(ui.TextDisplay("\n\n".join(lines)))

        if self.flash:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(f"-# {self.flash}"))

        items.append(ui.Separator())

        options: list = []
        for key, data in self.entries:
            owned = key in self.owned_ids
            tag = " · owned" if owned else ""
            options.append(
                SelectOption(
                    label=f"{data['name']} — {fmt_short_money(data['cost'])}{tag}"[:100],
                    value=key,
                    description=f"earns {fmt_short_money(data['earnings'])}/h"[:100],
                    emoji=data["emoji"],
                )
            )

        select = ui.Select(
            placeholder=await self.ctx.tr("cogs.eco.business_shop.select_placeholder"),
            options=options,
            min_values=1,
            max_values=1,
        )

        async def _picked(interaction: discord.Interaction):
            picked_key = select.values[0]
            await self._enter_confirm(interaction, picked_key)

        select.callback = _picked
        items.append(ui.ActionRow(select))

        if self.total_pages > 1:

            async def _prev(interaction: discord.Interaction):
                self.index = max(0, self.index - 1)
                self.flash = None
                await self.build()
                await _safe_view_edit(interaction, self)

            async def _next(interaction: discord.Interaction):
                self.index = min(self.total_pages - 1, self.index + 1)
                self.flash = None
                await self.build()
                await _safe_view_edit(interaction, self)

            items.append(
                ui.ActionRow(
                    _make_nav_button(
                        EMOJIS.PAGINATOR.LEFT or "⬅",
                        disabled=self.index == 0,
                        on_click=_prev,
                    ),
                    _make_nav_button(
                        f"{self.index + 1}/{self.total_pages}",
                        disabled=True,
                        on_click=None,
                    ),
                    _make_nav_button(
                        EMOJIS.PAGINATOR.RIGHT or "➡",
                        disabled=self.index >= self.total_pages - 1,
                        on_click=_next,
                    ),
                )
            )

        self.add_item(ui.Container(*items, accent_colour=COLORS.NEUTRAL))

    async def _build_confirm(self):
        data = BUSINESSES[self.pending_key]
        cost = data["cost"]
        after = self.pending_wallet - cost

        items: list = []
        items.append(ui.TextDisplay(f"## {self.ctx.author.display_name} · Confirm transaction"))
        items.append(
            ui.TextDisplay(
                f"### {data['emoji']} Buy {data['name']}\n"
                f"-# Earns **{fmt_money(data['earnings'])}/h** at base tier · "
                f"upgrade later for more."
            )
        )
        items.append(ui.Separator())
        items.append(ui.TextDisplay(f"**Cost:** ```ansi\n\x1b[1;31m-{fmt_money(cost)}\x1b[0m\n```"))
        items.append(ui.TextDisplay(f"**Wallet now:** ```\n{fmt_money(self.pending_wallet)}\n```"))
        items.append(
            ui.TextDisplay(f"**Wallet after:** ```ansi\n\x1b[1;32m{fmt_money(after)}\x1b[0m\n```")
        )
        items.append(ui.Separator())

        confirm_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.business_shop.confirm_button"),
            style=ButtonStyle.secondary,
            emoji=EMOJIS.CONTEXT.APPROVE or "✅",
        )

        async def _confirm(interaction: discord.Interaction):
            await self._do_purchase(interaction)

        confirm_btn.callback = _confirm

        cancel_btn = ui.Button(
            label=await self.ctx.tr("cogs.eco.business_shop.cancel_button"),
            style=ButtonStyle.secondary,
            emoji=EMOJIS.CONTEXT.DENY or "❌",
        )

        async def _cancel(interaction: discord.Interaction):
            self.pending_key = None
            self.flash = await self.ctx.tr("cogs.eco.business_shop.cancelled")
            await self.build()
            await _safe_view_edit(interaction, self)

        cancel_btn.callback = _cancel

        items.append(ui.ActionRow(confirm_btn, cancel_btn))
        self.add_item(ui.Container(*items, accent_colour=COLORS.WARN))

    async def _enter_confirm(
        self,
        interaction: discord.Interaction,
        key: str,
    ):
        if key in self.owned_ids:
            return await interaction.response.send_message(
                await self.ctx.tr("cogs.eco.business_shop.already_owned"),
                ephemeral=True,
            )
        if key not in BUSINESSES:
            return await interaction.response.send_message(
                await self.ctx.tr("cogs.eco.business_shop.unknown_business"),
                ephemeral=True,
            )
        bal = await get_balance(self.bot.db, self.ctx.author.id)
        wallet = int(bal["wallet"])
        if wallet < BUSINESSES[key]["cost"]:
            return await interaction.response.send_message(
                await self.ctx.tr(
                    "cogs.eco.business_shop.insufficient_funds",
                    wallet=f"{wallet:,}",
                    cost=f"{BUSINESSES[key]['cost']:,}",
                ),
                ephemeral=True,
            )
        self.pending_key = key
        self.pending_wallet = wallet
        self.flash = None
        await self.build()
        await _safe_view_edit(interaction, self)

    async def _do_purchase(
        self,
        interaction: discord.Interaction,
    ):
        key = self.pending_key
        if not key:
            return
        data = BUSINESSES[key]
        db = self.bot.db
        ok = await remove_currency(db, interaction.user.id, data["cost"])
        if not ok:
            self.pending_key = None
            self.flash = await self.ctx.tr(
                "cogs.eco.business_shop.deduct_failed",
                cost=fmt_money(data["cost"]),
            )
            await self.build()
            return await _safe_view_edit(interaction, self)
        await db.execute(
            "INSERT INTO economy.businesses (user_id, business_id) VALUES ($1, $2)",
            interaction.user.id,
            key,
        )
        self.owned_ids.add(key)
        self.pending_key = None
        self.flash = await self.ctx.tr(
            "cogs.eco.business_shop.purchase_success",
            business_name=data["name"],
            emoji=data["emoji"],
            cost=fmt_money(data["cost"]),
        )
        await self.build()
        await _safe_view_edit(interaction, self)


class CollectReceiptView(ui.LayoutView):
    def __init__(
        self,
        ctx: Context,
        breakdown: list,
        total: int,
        before_wallet: int,
        after_wallet: int,
        events: list,
        empty_text: str = "Nothing to collect right now.",
    ):
        super().__init__(timeout=120)
        self.ctx = ctx
        self.breakdown = breakdown
        self.total = total
        self.before_wallet = before_wallet
        self.after_wallet = after_wallet
        self.events = events
        self.empty_text = empty_text
        self.build()

    def build(self):
        self.clear_items()
        items: list = []
        items.append(ui.TextDisplay(f"## {self.ctx.author.display_name}'s collect"))
        wallet_e = EMOJIS.ECONOMY.WALLET or "💰"
        items.append(
            ui.TextDisplay(
                f"{wallet_e} Wallet: **${self.before_wallet:,}** → **${self.after_wallet:,}**  ·  "
                f"Total received: **${self.total:,}**"
            )
        )
        items.append(ui.Separator())

        if not self.breakdown:
            items.append(ui.TextDisplay(self.empty_text))
        else:
            for emoji, label, amt, extra in self.breakdown:
                line = f"{emoji} **{label}** — **${amt:,}**"
                if extra:
                    line += f"  *({extra})*"
                items.append(ui.TextDisplay(line))

        if self.events:
            items.append(ui.Separator())
            for msg in self.events:
                items.append(ui.TextDisplay(f"-# {msg}"))

        accent = COLORS.APPROVE if self.total > 0 else COLORS.NEUTRAL
        self.add_item(ui.Container(*items, accent_colour=accent))


class ManagerOfferView(ui.View):
    def __init__(
        self,
        requester: discord.Member,
        target: discord.Member,
        labels: Optional[dict] = None,
    ):
        super().__init__(timeout=120)
        self.requester = requester
        self.target = target
        self.value: Optional[bool] = None
        self.message: Optional[discord.Message] = None
        if labels:
            for child in self.children:
                if getattr(child, "callback", None) is None:
                    continue
                cb_name = getattr(child.callback, "__name__", "")
                if cb_name == "accept" and "accept" in labels:
                    child.label = labels["accept"]
                elif cb_name == "decline" and "decline" in labels:
                    child.label = labels["decline"]

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id != self.target.id:
            locale = await resolve_locale(
                interaction.client,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            await interaction.response.send_message(
                await tr("cogs.eco.manager_offer.wrong_user", locale=locale),
                ephemeral=True,
            )
            return False
        return True

    @ui.button(
        label="Accept",
        style=ButtonStyle.success,
    )
    async def accept(
        self,
        interaction: discord.Interaction,
        _: ui.Button,
    ):
        self.value = True
        for child in self.children:
            child.disabled = True
        await interaction.response.defer()
        self.stop()

    @ui.button(
        label="Decline",
        style=ButtonStyle.danger,
    )
    async def decline(
        self,
        interaction: discord.Interaction,
        _: ui.Button,
    ):
        self.value = False
        for child in self.children:
            child.disabled = True
        await interaction.response.defer()
        self.stop()


class ProfileMixin(BaseEcoMixin):
    @hybrid_group(
        name="econ",
        aliases=["economy"],
        description="Economy hub — profile + admin.",
        invoke_without_command=True,
    )
    async def econ(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @econ.command(
        name="profile", description="View your economy profile.", aliases=["me"], brief="@wanderer"
    )
    async def econ_profile(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        await self._render_profile(ctx, member)

    @econ.command(
        name="title",
        description="Set the title shown on your profile (must be earned). Pass 'clear' to remove.",
        brief="tycoon",
    )
    async def econ_title(
        self,
        ctx: Context,
        *,
        title: Optional[str] = None,
    ):
        db = self.bot.db
        await ensure_account(db, ctx.author.id)

        if title is None:
            return await self._show_titles(ctx)

        key = title.strip().lower()

        if key in {"clear", "none", "reset", "remove"}:
            await db.execute(
                "UPDATE economy.users SET selected_title = NULL WHERE user_id = $1",
                ctx.author.id,
            )
            return await ctx.approve(await ctx.tr("cogs.eco.econ_title.cleared"))

        earned = await self._earned_titles_for(ctx.author.id)
        match = next(
            (t for t in earned if t["key"].lower() == key or t["name"].lower() == key),
            None,
        )
        if match is None:
            return await ctx.warn(
                await ctx.tr("cogs.eco.econ_title.not_earned", prefix=ctx.clean_prefix)
            )

        await db.execute(
            "UPDATE economy.users SET selected_title = $1 WHERE user_id = $2",
            match["key"],
            ctx.author.id,
        )
        await ctx.approve(
            await ctx.tr("cogs.eco.econ_title.set", emoji=match["emoji"], name=match["name"])
        )

    async def _earned_titles_for(self, user_id: int) -> list[dict]:
        db = self.bot.db
        bal = await get_balance(db, user_id)
        acc = await db.fetchrow("SELECT * FROM economy.users WHERE user_id = $1", user_id)
        xp = int(bal["xp"])
        level, _, _ = calculate_level_progress(xp)

        owned_business_rows = await db.fetch(
            "SELECT business_id FROM economy.businesses WHERE user_id = $1",
            user_id,
        )
        biz_owned = len(owned_business_rows)
        rep_count = await get_rep_count(db, user_id)
        pray_streak_row = await get_pray_streak(db, user_id)
        pray_streak = int(pray_streak_row.get("streak") or 0)
        lab_row = await db.fetchrow(
            "SELECT upgrade_level FROM economy.labs WHERE user_id = $1",
            user_id,
        )
        lab_level = int(lab_row["upgrade_level"]) if lab_row else 0
        net_worth = int(bal["wallet"]) + int(bal["bank"])

        earned_keys = evaluate_titles(
            level=level,
            net_worth=net_worth,
            owned_business_count=biz_owned,
            lab_level=lab_level,
            rep_count=rep_count,
            pray_streak=pray_streak,
        )
        titles = [t for t in TITLE_DEFINITIONS if t["key"] in earned_keys]

        ach_rows = await get_user_achievements(db, user_id)
        for r in ach_rows:
            ach = achievement_template(r["achievement_id"])
            if not ach:
                continue
            titles.append({"key": ach["id"], "name": ach["title"], "emoji": ach["emoji"]})
        return titles

    async def _show_titles(self, ctx: Context) -> None:
        titles = await self._earned_titles_for(ctx.author.id)
        if not titles:
            return await ctx.warn(await ctx.tr("cogs.eco.econ_title.none_earned"))
        current = await self.bot.db.fetchval(
            "SELECT selected_title FROM economy.users WHERE user_id = $1",
            ctx.author.id,
        )
        lines = []
        for t in titles:
            marker = " · *current*" if current and t["key"] == current else ""
            lines.append(f"{t['emoji']} **{t['name']}** — `{t['key']}`{marker}")
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=f"{ctx.author.display_name} — Earned Titles",
            icon_url=getattr(ctx.author.display_avatar, "url", None),
        )
        em.description = "\n".join(lines) + await ctx.tr(
            "cogs.eco.econ_title.footer", prefix=ctx.clean_prefix
        )
        await ctx.send(embed=em)

    async def _render_profile(
        self,
        ctx: Context,
        member: Optional[discord.Member],
    ):
        target = member or ctx.author
        db = self.bot.db
        await ensure_account(db, target.id)
        bal = await get_balance(db, target.id)
        acc = await db.fetchrow(
            "SELECT * FROM economy.users WHERE user_id = $1",
            target.id,
        )

        xp = int(bal["xp"])
        level, xp_curr_progress, xp_needed = calculate_level_progress(xp)

        job_data = JOBS.get(acc.get("job")) if acc and acc.get("job") else None
        job_str = (
            f"{job_data['emoji']} {job_data['name']}"
            if job_data
            else await ctx.tr("cogs.eco.profile.unemployed")
        )

        inv = await get_inventory(db, target.id)
        inv_count = sum(i["quantity"] for i in inv)

        owned_business_rows = await db.fetch(
            "SELECT business_id FROM economy.businesses WHERE user_id = $1",
            target.id,
        )
        biz_owned = len(owned_business_rows)

        rep_count = await get_rep_count(db, target.id)
        pray_streak_row = await get_pray_streak(db, target.id)
        pray_streak = int(pray_streak_row.get("streak") or 0)

        blessing = await get_active_blessing(db, target.id)

        lab_row = await db.fetchrow(
            "SELECT upgrade_level FROM economy.labs WHERE user_id = $1",
            target.id,
        )
        lab_level = int(lab_row["upgrade_level"]) if lab_row else 0

        net_worth = int(bal["wallet"]) + int(bal["bank"])
        earned_keys = evaluate_titles(
            level=level,
            net_worth=net_worth,
            owned_business_count=biz_owned,
            lab_level=lab_level,
            rep_count=rep_count,
            pray_streak=pray_streak,
        )
        titles = [t for t in TITLE_DEFINITIONS if t["key"] in earned_keys]

        ach_rows = await get_user_achievements(db, target.id)
        for r in ach_rows:
            ach = achievement_template(r["achievement_id"])
            if not ach:
                continue
            titles.append(
                {
                    "key": ach["id"],
                    "name": ach["title"],
                    "emoji": ach["emoji"],
                }
            )

        biggest_win = await db.fetchval(
            """
            SELECT MAX(amount) FROM economy.transactions
            WHERE user_id = $1 AND amount > 0
            """,
            target.id,
        )
        total_earned = await db.fetchval(
            """
            SELECT COALESCE(SUM(amount), 0) FROM economy.transactions
            WHERE user_id = $1 AND amount > 0
            """,
            target.id,
        )
        opened_at = acc.get("created_at") if acc else None
        career = {
            "biggest_win": int(biggest_win or 0),
            "total_earned": int(total_earned or 0),
            "opened": opened_at,
        }

        bundle = {
            "wallet": int(bal["wallet"]),
            "bank": int(bal["bank"]),
            "bank_max": int(bal["bank_max"]),
            "xp": xp,
            "xp_curr_progress": xp_curr_progress,
            "xp_needed": xp_needed,
            "level": level,
            "job_str": job_str,
            "daily_streak": int(acc.get("daily_streak", 0)) if acc else 0,
            "inv_count": inv_count,
            "rep_count": rep_count,
            "pray_streak": pray_streak,
            "biz_owned": biz_owned,
            "blessing": blessing,
            "titles": titles,
            "career": career,
            "selected_title": acc.get("selected_title") if acc else None,
        }

        view = ProfileView(ctx, target, bundle)
        await view.build()
        view.message = await ctx.send(view=view)

    @econ.command(
        name="config",
        aliases=["manage"],
        description="Open the admin panel for the economy.",
    )
    @FakePerms("manage_guild")
    async def econ_admin(
        self,
        ctx: Context,
    ):
        gs = await get_guild_settings(self.bot.db, ctx.guild.id)
        view = AdminPanelView(ctx, gs)
        await view.build()
        view.message = await ctx.send(view=view)

    @econ.command(
        name="reset",
        description="Reset all guild economy settings to defaults.",
    )
    @FakePerms("manage_guild")
    async def econ_reset(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            "DELETE FROM economy.guild_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("cogs.eco.econ_reset.success"))

    @command(
        name="rep",
        description="Give a rep to another user (24h cooldown).",
        brief="@wanderer",
    )
    async def rep(
        self,
        ctx: Context,
        member: discord.Member,
    ):
        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.eco.rep.no_bot"))
        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.rep.no_self"))

        db = self.bot.db
        await ensure_account(db, member.id)
        last = await last_rep_given_at(db, ctx.author.id)
        now = datetime.now(timezone.utc)
        if last is not None:
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            delta = (now - last).total_seconds()
            if delta < REP_COOLDOWN:
                remain = int(REP_COOLDOWN - delta)
                return await ctx.warn(
                    await ctx.tr("cogs.eco.rep.on_cooldown", remaining=_hms(remain))
                )

        gs = await get_guild_settings(db, ctx.guild.id) if ctx.guild else GUILD_SETTINGS_DEFAULTS
        xp_amount = min(max(0, int(gs.get("rep_xp", 50))), 500)
        cash_amount = min(max(0, int(gs.get("rep_cash", 250))), 5000)

        await record_rep(db, ctx.author.id, member.id)
        await update_quest_progress(db, ctx.author.id, "rep_given")
        if xp_amount > 0:
            await add_xp(db, member.id, xp_amount)
        if cash_amount > 0:
            await add_currency(db, member.id, cash_amount)
            await db.execute(
                """
                INSERT INTO economy.transactions (user_id, type, amount, currency, description)
                VALUES ($1, 'rep', $2, 'aura', $3)
                """,
                member.id,
                cash_amount,
                f"rep from {ctx.author.id}",
            )

        total_rep = await get_rep_count(db, member.id)
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.rep.success",
                member_mention=member.mention,
                xp=xp_amount,
                cash=f"{cash_amount:,}",
                total_reps=total_rep,
                plural="s" if total_rep != 1 else "",
            )
        )

    @command(
        name="pray",
        description="Pray for a friend (or yourself) to bless their earnings.",
        brief="@wanderer",
    )
    async def pray(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        target = member or ctx.author
        if target.bot:
            return await ctx.warn(await ctx.tr("cogs.eco.pray.no_bot"))

        db = self.bot.db
        await ensure_account(db, target.id)
        cur = await get_pray_streak(db, ctx.author.id)
        last = cur.get("last_pray")
        now = datetime.now(timezone.utc)
        if last is not None:
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            delta = (now - last).total_seconds()
            if delta < PRAY_COOLDOWN:
                remain = int(PRAY_COOLDOWN - delta)
                return await ctx.warn(
                    await ctx.tr("cogs.eco.pray.on_cooldown", remaining=_hms(remain))
                )

        new_streak = await bump_pray_streak(db, ctx.author.id)

        gs = await get_guild_settings(db, ctx.guild.id) if ctx.guild else GUILD_SETTINGS_DEFAULTS
        step = float(gs.get("pray_buff_pct", 0.05))
        cap = float(gs.get("pray_buff_cap", 0.35))
        self_factor = float(gs.get("pray_self_factor", 0.5))
        duration = int(gs.get("pray_duration", PRAY_DEFAULT_DURATION))

        raw = step * new_streak
        if raw > cap:
            raw = cap
        if raw > 0.5:
            raw = 0.5

        if target.id == ctx.author.id:
            raw *= self_factor

        if raw > 0.5:
            raw = 0.5

        await grant_blessing(
            db,
            user_id=target.id,
            granted_by=ctx.author.id,
            multiplier=raw,
            duration_seconds=duration,
        )
        await update_quest_progress(db, ctx.author.id, "pray_count")
        await update_quest_progress(db, target.id, "blessing_recv")

        pct_str = f"{raw * 100:.0f}%"
        end_unix = int((now + timedelta(seconds=duration)).timestamp())
        if target.id == ctx.author.id:
            await ctx.approve(
                await ctx.tr(
                    "cogs.eco.pray.success_self",
                    streak=new_streak,
                    pct=pct_str,
                    expires=end_unix,
                )
            )
        else:
            await ctx.approve(
                await ctx.tr(
                    "cogs.eco.pray.success_other",
                    target_mention=target.mention,
                    streak=new_streak,
                    pct=pct_str,
                    expires=end_unix,
                )
            )

    @command(
        name="cooldown",
        aliases=["cd", "ready"],
        description="See every command cooldown and passive earner ready time.",
    )
    async def timers(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        now = time.time()
        bundle = await self._build_timers_bundle(ctx, db, now)
        em1 = await self._cooldowns_embed(ctx, bundle)
        em2 = await self._passive_embed(ctx, bundle)
        paginator = Paginator(ctx, entries=[em1, em2], per_page=1)
        await paginator.start()

    async def _cooldowns_embed(
        self,
        ctx: Context,
        bundle: dict,
    ) -> Embed:
        ce = EMOJIS.CONTEXT
        ready_icon = ce.APPROVE or "✅"
        cooling_icon = ce.COOLDOWN or "⏳"

        ready_cmds: list = []
        cooling_cmds: list = []
        now = bundle["now"]
        for cmd, total in COOLDOWNS.items():
            used_at = bundle["cooldown_map"].get(cmd)
            label = COOLDOWN_LABELS.get(cmd, f"{total}s")
            if used_at is None:
                ready_cmds.append((cmd, label, None))
                continue
            available_at = used_at + total
            if available_at <= now:
                ready_cmds.append((cmd, label, None))
            else:
                cooling_cmds.append((cmd, label, int(available_at)))
        cooling_cmds.sort(key=lambda t: t[2])
        ready_cmds.sort(key=lambda t: t[0])

        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=f"{ctx.author.display_name}'s cooldowns",
            icon_url=ctx.author.display_avatar.url,
        )
        em.description = f"{cooling_icon} on cooldown · {ready_icon} ready to use"

        def _chunk_lines(lines: list[str], limit: int = 1000) -> list[str]:
            out, current, length = [], [], 0
            for line in lines:
                added = len(line) + (1 if current else 0)
                if length + added > limit and current:
                    out.append("\n".join(current))
                    current, length = [line], len(line)
                else:
                    current.append(line)
                    length += added
            if current:
                out.append("\n".join(current))
            return out

        if cooling_cmds:
            cooling_lines = [
                f"{cooling_icon} `{cmd}` — <t:{ts}:R>  ·  *{lbl}*" for cmd, lbl, ts in cooling_cmds
            ]
            for i, chunk in enumerate(_chunk_lines(cooling_lines)):
                name = f"On cooldown — {len(cooling_cmds)}" if i == 0 else "​"
                em.add_field(name=name, value=chunk, inline=False)

        if ready_cmds:
            ready_lines = [f"`{cmd}`" for cmd, _, _ in ready_cmds]
            joined = " ".join(ready_lines)
            if len(joined) <= 1000:
                em.add_field(
                    name=f"{ready_icon} Ready — {len(ready_cmds)}",
                    value=joined,
                    inline=False,
                )
            else:
                for i, chunk in enumerate(_chunk_lines(ready_lines)):
                    name = f"{ready_icon} Ready — {len(ready_cmds)}" if i == 0 else "​"
                    em.add_field(name=name, value=chunk, inline=False)

        if not cooling_cmds and not ready_cmds:
            em.add_field(
                name=await ctx.tr("cogs.eco.cooldown.none_tracked"),
                value=await ctx.tr("cogs.eco.cooldown.run_first"),
                inline=False,
            )

        return em

    async def _passive_embed(
        self,
        ctx: Context,
        bundle: dict,
    ) -> Embed:
        E = EMOJIS.ECONOMY
        ce = EMOJIS.CONTEXT
        ready_icon = ce.APPROVE or "✅"
        cool_icon = ce.COOLDOWN or "⏳"

        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=f"{ctx.author.display_name}'s passive earners",
            icon_url=ctx.author.display_avatar.url,
        )
        em.description = await ctx.tr("cogs.eco.passive.description")

        b = bundle
        now = b["now"]

        if b["pending_salary"] > 0:
            salary_val = await ctx.tr(
                "cogs.eco.passive.salary_pending",
                amount=fmt_money(b["pending_salary"]),
            )
        else:
            salary_val = await ctx.tr("cogs.eco.passive.nothing_pending")
        em.add_field(
            name=f"{E.SALARY or '💼'} Salary",
            value=salary_val,
            inline=True,
        )

        if b["last_daily_avail_at"] is None or b["last_daily_avail_at"] <= now:
            daily_val = f"{ready_icon} ready"
        else:
            daily_val = f"{cool_icon} <t:{int(b['last_daily_avail_at'])}:R>"
        em.add_field(
            name=f"{E.DAILY or '📅'} Daily",
            value=daily_val,
            inline=True,
        )

        if b["last_vote_claim_avail_at"] is None or b["last_vote_claim_avail_at"] <= now:
            vote_val = f"{ready_icon} ready"
        else:
            vote_val = f"{cool_icon} <t:{int(b['last_vote_claim_avail_at'])}:R>"
        em.add_field(
            name=f"{E.VOTE or '🗳️'} Vote claim",
            value=vote_val,
            inline=True,
        )

        if b["lab_rate"] > 0:
            lab_val = f"{fmt_money(b['lab_accrued'])} accrued · {fmt_money(b['lab_rate'])}/h"
        else:
            lab_val = await ctx.tr("cogs.eco.passive.lab_idle")
        em.add_field(
            name=f"{E.LAB or '🧪'} Lab",
            value=lab_val,
            inline=True,
        )

        if b["biz_count"] > 0:
            biz_val = f"{b['biz_count']} owned · ~{fmt_money(b['biz_accrued_total'])} accrued"
        else:
            biz_val = await ctx.tr("cogs.eco.passive.no_biz")
        em.add_field(
            name=f"{E.BUSINESS or '🏢'} Businesses",
            value=biz_val,
            inline=True,
        )

        if b["invest_active"] > 0:
            if b["invest_ready"] > 0:
                inv_val = f"{ready_icon} **{b['invest_ready']}/{b['invest_active']}** matured"
            else:
                inv_val = (
                    f"{cool_icon} {b['invest_active']} active · "
                    f"next <t:{int(b['invest_next_maturity'])}:R>"
                )
        else:
            inv_val = await ctx.tr("cogs.eco.passive.no_invest")
        em.add_field(
            name=f"{E.INVESTMENT or '📈'} Investments",
            value=inv_val,
            inline=True,
        )

        if b["pray_avail_at"] is None or b["pray_avail_at"] <= now:
            pray_val = f"{ready_icon} ready · streak **{b['pray_streak']}**"
        else:
            pray_val = (
                f"{cool_icon} <t:{int(b['pray_avail_at'])}:R> · streak **{b['pray_streak']}**"
            )
        em.add_field(
            name=f"{E.SHIELD or '🙏'} Pray",
            value=pray_val,
            inline=True,
        )

        if b["rep_avail_at"] is None or b["rep_avail_at"] <= now:
            rep_val = f"{ready_icon} ready"
        else:
            rep_val = f"{cool_icon} <t:{int(b['rep_avail_at'])}:R>"
        em.add_field(
            name=f"{E.SHARE or '👍'} Rep",
            value=rep_val,
            inline=True,
        )

        if b["blessing"]:
            bl = b["blessing"]
            pct = int(float(bl["multiplier"]) * 100)
            blessing_val = f"+{pct}% · expires <t:{int(bl['expires_at'].timestamp())}:R>"
        else:
            blessing_val = await ctx.tr("cogs.eco.passive.no_blessing")
        em.add_field(
            name=f"{E.GIFT or '✨'} Blessing",
            value=blessing_val,
            inline=True,
        )

        return em

    async def _build_timers_bundle(
        self,
        ctx: Context,
        db,
        now: float,
    ) -> dict:
        cd_rows = await db.fetch(
            "SELECT command, used_at FROM economy.cooldowns WHERE user_id = $1",
            ctx.author.id,
        )
        cooldown_map = {r["command"]: float(r["used_at"]) for r in cd_rows}

        user_row = await db.fetchrow(
            """
            SELECT pending_salary, last_daily, last_weekly, last_month, last_vote_claim
            FROM economy.users WHERE user_id = $1
            """,
            ctx.author.id,
        )
        pending_salary = int(user_row["pending_salary"] or 0) if user_row else 0
        last_daily = user_row["last_daily"] if user_row else None
        last_weekly = user_row["last_weekly"] if user_row else None
        last_month = user_row["last_month"] if user_row else None
        last_vote_claim = user_row["last_vote_claim"] if user_row else None

        def _ts_or_none(value):
            if value is None:
                return None
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.timestamp()

        for cmd, value in (
            ("daily", last_daily),
            ("weekly", last_weekly),
            ("monthly", last_month),
            ("vote", last_vote_claim),
        ):
            ts = _ts_or_none(value)
            if ts is not None:
                cooldown_map[cmd] = ts

        last_daily_avail_at = (_ts_or_none(last_daily) or 0) + 86400 if last_daily else None
        last_vote_claim_avail_at = (
            (_ts_or_none(last_vote_claim) or 0) + 43200 if last_vote_claim else None
        )

        lab_row = await db.fetchrow(
            "SELECT ampoules, upgrade_level, energy, overdrive_until, last_collected FROM economy.labs WHERE user_id = $1",
            ctx.author.id,
        )
        lab_rate = 0
        lab_accrued = 0
        if lab_row:
            boost = await _user_lab_boost(self.bot, ctx.author.id)
            lab_rate = _lab_rate(
                int(lab_row["ampoules"]), int(lab_row["upgrade_level"]), boost=boost
            )
            last = lab_row["last_collected"]
            if last and last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            if last:
                hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600
                energy = int(lab_row.get("energy", 0))
                actual_hours = min(hours, energy / 100.0)
                lab_accrued = int(lab_rate * actual_hours)

                overdrive = lab_row.get("overdrive_until")
                if overdrive:
                    if overdrive.tzinfo is None:
                        overdrive = overdrive.replace(tzinfo=timezone.utc)
                    if overdrive > datetime.now(timezone.utc):
                        lab_accrued *= 2

                lab_accrued = min(lab_accrued, LAB_CONFIG.get("max_lab_value", 1_000_000))

        biz_rows = await db.fetch(
            "SELECT business_id, last_collected FROM economy.businesses WHERE user_id = $1",
            ctx.author.id,
        )
        biz_total_accrued = 0
        biz_count = len(biz_rows)
        for r in biz_rows:
            data = BUSINESSES.get(r["business_id"])
            if not data:
                continue
            tier = await get_business_tier(db, ctx.author.id, r["business_id"])
            hourly = business_tier_earnings(r["business_id"], tier)
            last = r["last_collected"]
            if last and last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            if last:
                hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600
                biz_total_accrued += int(hours * hourly)

        invest_rows = await db.fetch(
            """
            SELECT end_time FROM economy.investments
            WHERE user_id = $1 AND NOT claimed
            ORDER BY end_time
            """,
            ctx.author.id,
        )
        invest_active = len(invest_rows)
        invest_ready = 0
        invest_next_maturity = None
        for r in invest_rows:
            ts = r["end_time"]
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts.timestamp() <= now:
                invest_ready += 1
            elif invest_next_maturity is None:
                invest_next_maturity = ts.timestamp()

        pray = await get_pray_streak(db, ctx.author.id)
        pray_streak = int(pray.get("streak") or 0)
        pray_avail_at = None
        if pray.get("last_pray") is not None:
            ts = pray["last_pray"]
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            pray_avail_at = ts.timestamp() + PRAY_COOLDOWN

        last_rep = await last_rep_given_at(db, ctx.author.id)
        rep_avail_at = None
        if last_rep is not None:
            ts = last_rep
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            rep_avail_at = ts.timestamp() + REP_COOLDOWN

        blessing = await get_active_blessing(db, ctx.author.id)

        return {
            "now": now,
            "cooldown_map": cooldown_map,
            "pending_salary": pending_salary,
            "last_daily_avail_at": last_daily_avail_at,
            "last_vote_claim_avail_at": last_vote_claim_avail_at,
            "lab_rate": lab_rate,
            "lab_accrued": lab_accrued,
            "biz_count": biz_count,
            "biz_accrued_total": biz_total_accrued,
            "invest_active": invest_active,
            "invest_ready": invest_ready,
            "invest_next_maturity": invest_next_maturity,
            "pray_streak": pray_streak,
            "pray_avail_at": pray_avail_at,
            "rep_avail_at": rep_avail_at,
            "blessing": blessing,
        }

    @hybrid_group(
        name="lab",
        description="Manage your laboratory.",
        invoke_without_command=True,
    )
    async def lab(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @lab.command(
        name="info",
        description="View your laboratory status.",
    )
    async def lab_info(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        await db.execute(
            "INSERT INTO economy.labs (user_id) VALUES ($1) ON CONFLICT DO NOTHING",
            ctx.author.id,
        )
        lab = await db.fetchrow(
            "SELECT * FROM economy.labs WHERE user_id = $1",
            ctx.author.id,
        )

        ampoules = int(lab["ampoules"])
        level = int(lab["upgrade_level"])
        boost = await _user_lab_boost(self.bot, ctx.author.id)
        rate = _lab_rate(ampoules, level, boost=boost)
        max_ampoules = _lab_max_ampoules(level)
        next_cost = int(
            LAB_CONFIG["upgrade_base_cost"]
            * (LAB_CONFIG["upgrade_cost_multiplier"] ** max(0, level - 1))
        )
        invested = ampoules * LAB_CONFIG["ampoule_price"]

        last = lab["last_collected"]
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600

        energy = int(lab.get("energy", 0))
        max_hours = energy / 100.0
        actual_hours = min(hours, max_hours)
        accrued = int(rate * actual_hours)

        overdrive = lab.get("overdrive_until")
        overdrive_str = ""
        if overdrive:
            if overdrive.tzinfo is None:
                overdrive = overdrive.replace(tzinfo=timezone.utc)
            if overdrive > datetime.now(timezone.utc):
                accrued *= 2
                overdrive_str = f" **[OVERDRIVE active until <t:{int(overdrive.timestamp())}:t>]**"

        parts = int(lab.get("lab_parts", 0))

        E = EMOJIS.ECONOMY
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=f"{ctx.author.display_name}'s laboratory",
            icon_url=ctx.author.display_avatar.url,
        )
        em.description = f"{E.LAB} " + await ctx.tr("cogs.eco.lab_info.description")

        lab_max_level = LAB_CONFIG.get("lab_max_level", 10)
        em.add_field(
            name=f"{E.GAMBLING_CHART or '📊'} Tier",
            value=f"```\nLevel {level}/{lab_max_level}\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.LAB or '🧪'} Ampoules",
            value=f"```\n{ampoules:,}\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.GAMBLING_COIN or '💰'} Max ampoules",
            value=f"```\n{max_ampoules:,}\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.GAMBLING_TREND or '📈'} Earnings rate",
            value=f"```ansi\n\x1b[1;32m{fmt_money(rate)}/h\x1b[0m\n```{overdrive_str}",
            inline=True,
        )
        em.add_field(
            name=f"{E.CASH} Accrued",
            value=f"```ansi\n\x1b[1;32m{fmt_money(accrued)}\x1b[0m\n```",
            inline=True,
        )
        em.add_field(
            name=f"⚡ Energy",
            value=f"```\n{energy:,} / 2,400\n```",
            inline=True,
        )
        em.add_field(
            name=f"🔧 Lab Parts",
            value=f"```\n{parts:,}\n```",
            inline=True,
        )
        max_lab_value = LAB_CONFIG.get("max_lab_value", 1_000_000)
        em.add_field(
            name=f"{E.BANK} Lab value",
            value=f"```\n{fmt_money(min(invested, max_lab_value))}\n```",
            inline=True,
        )
        if level < lab_max_level:
            em.add_field(
                name=f"{E.GAMBLING_COIN or '💰'} Next upgrade",
                value=f"```\n{fmt_money(next_cost)}\n```",
                inline=True,
            )
            req_base = LAB_CONFIG.get("required_ampoules_base", 1000)
            req_mult = LAB_CONFIG.get("required_ampoules_multiplier", 1.25)
            max_amp = LAB_CONFIG.get("max_ampoules_per_level", 1000) * level
            required_ampoules = int(
                min(
                    req_base * (req_mult ** max(0, level - 1)),
                    max_amp * 0.75,
                )
            )
            em.add_field(
                name=f"{E.LAB or '🧪'} Upgrade req.",
                value=f"```\n{ampoules:,}/{required_ampoules:,} ampoules\n```",
                inline=True,
            )
            footer = await ctx.tr("cogs.eco.lab_info.footer", prefix=ctx.prefix)
        else:
            footer = await ctx.tr("cogs.eco.lab_info.footer_maxed", prefix=ctx.prefix)

        em.set_footer(
            text=footer,
        )
        await ctx.send(embed=em)

    @lab.command(
        name="ampoules",
        description="Buy ampoules for your lab.",
        brief="10",
    )
    async def lab_ampoules(
        self,
        ctx: Context,
        amount: int,
    ):
        if amount <= 0:
            return await ctx.warn(await ctx.tr("common.amount_positive"))
        if amount > 10_000:
            return await ctx.warn(await ctx.tr("cogs.eco.lab_ampoules.max_at_once"))

        db = self.bot.db
        await db.execute(
            "INSERT INTO economy.labs (user_id) VALUES ($1) ON CONFLICT DO NOTHING",
            ctx.author.id,
        )
        lab = await db.fetchrow(
            "SELECT ampoules, upgrade_level, lab_parts FROM economy.labs WHERE user_id = $1",
            ctx.author.id,
        )
        current = int(lab["ampoules"])
        level = int(lab["upgrade_level"])
        parts = int(lab.get("lab_parts", 0))
        max_ampoules = _lab_max_ampoules(level)

        cost_parts = max(1, amount // 100)

        if current + amount > max_ampoules:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.lab_ampoules.max_capacity",
                    level=level,
                    max=f"{max_ampoules:,}",
                )
            )

        if parts < cost_parts:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.lab_ampoules.insufficient_parts",
                    needed=f"{cost_parts:,}",
                    amount=f"{amount:,}",
                    have=f"{parts:,}",
                )
            )

        cost = amount * LAB_CONFIG["ampoule_price"]
        ok = await self._confirm_spend(
            ctx,
            cost=cost,
            title=f"Buy {amount:,} ampoules",
            details=f"> Each ampoule costs **{fmt_money(LAB_CONFIG['ampoule_price'])}**.\n> Requires **{cost_parts:,}** Lab Parts.",
        )
        if not ok:
            return

        db = self.bot.db
        if not await remove_currency(db, ctx.author.id, cost):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.lab_ampoules.insufficient_funds",
                    cost=fmt_money(cost),
                    amount=amount,
                )
            )

        res = await db.execute(
            """
            UPDATE economy.labs
            SET ampoules = ampoules + $2,
                lab_parts = lab_parts - $3
            WHERE user_id = $1 AND lab_parts >= $3
            """,
            ctx.author.id,
            amount,
            cost_parts,
        )
        if res == "UPDATE 0":
            await add_currency(db, ctx.author.id, cost)
            return await ctx.warn(
                "Transaction failed: Insufficient lab parts (they might have been spent concurrently)."
            )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.lab_ampoules.success",
                amount=f"{amount:,}",
                cost=fmt_money(cost),
            )
        )

    @lab.command(
        name="upgrade",
        description="Upgrade your lab level.",
    )
    async def lab_upgrade(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        await db.execute(
            "INSERT INTO economy.labs (user_id) VALUES ($1) ON CONFLICT DO NOTHING",
            ctx.author.id,
        )
        lab = await db.fetchrow(
            "SELECT upgrade_level, ampoules, lab_parts FROM economy.labs WHERE user_id = $1",
            ctx.author.id,
        )
        level = int(lab["upgrade_level"])
        ampoules = int(lab["ampoules"])
        parts = int(lab.get("lab_parts", 0))
        lab_max_level = LAB_CONFIG.get("lab_max_level", 20)
        if level >= lab_max_level:
            return await ctx.warn(
                await ctx.tr("cogs.eco.lab_upgrade.already_max", max_level=lab_max_level)
            )

        req_base = LAB_CONFIG.get("required_ampoules_base", 1000)
        req_mult = LAB_CONFIG.get("required_ampoules_multiplier", 1.25)
        max_amp = LAB_CONFIG.get("max_ampoules_per_level", 1000) * level
        required_ampoules = int(
            min(
                req_base * (req_mult ** max(0, level - 1)),
                max_amp * 0.75,
            )
        )
        if ampoules < required_ampoules:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.lab_upgrade.insufficient_ampoules",
                    needed=f"{required_ampoules:,}",
                    level=level + 1,
                    have=f"{ampoules:,}",
                    prefix=ctx.prefix,
                )
            )

        cost = int(
            LAB_CONFIG["upgrade_base_cost"]
            * (LAB_CONFIG["upgrade_cost_multiplier"] ** max(0, level - 1))
        )
        cost_parts = level * 5

        if parts < cost_parts:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.lab_upgrade.insufficient_parts",
                    needed=f"{cost_parts:,}",
                    level=level + 1,
                    have=f"{parts:,}",
                )
            )

        ok = await self._confirm_spend(
            ctx,
            cost=cost,
            title=f"Upgrade lab to level {level + 1}",
            details=(
                f"Higher tiers earn more per ampoule per hour.\n"
                f"> Ampoule requirement: **{ampoules:,}/{required_ampoules:,}** {EMOJIS.CONTEXT.APPROVE or '✅'}\n"
                f"> Parts requirement: **{cost_parts:,} Lab Parts**"
            ),
        )
        if not ok:
            return

        if not await remove_currency(db, ctx.author.id, cost):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.lab_upgrade.insufficient_funds",
                    cost=fmt_money(cost),
                    level=level + 1,
                )
            )
        res = await db.execute(
            """
            UPDATE economy.labs 
            SET upgrade_level = upgrade_level + 1, 
                lab_parts = lab_parts - $2 
            WHERE user_id = $1 AND lab_parts >= $2 AND upgrade_level < $3
            """,
            ctx.author.id,
            cost_parts,
            lab_max_level,
        )
        if res == "UPDATE 0":
            await add_currency(db, ctx.author.id, cost)
            return await ctx.warn(
                f"Transaction failed: Insufficient lab parts or you have already reached the maximum tier ({lab_max_level})."
            )
        await update_quest_progress(db, ctx.author.id, "lab_upgrade")
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.lab_upgrade.success",
                level=level + 1,
                cost=fmt_money(cost),
            )
        )

    @hybrid_group(
        name="invest",
        aliases=["investment", "investments"],
        description="Run your investment portfolio.",
        invoke_without_command=True,
    )
    async def invest(
        self,
        ctx: Context,
    ):
        await self._render_offers(ctx)

    @invest.command(
        name="info",
        description="View only your active investments, with claim/withdraw controls.",
        aliases=["portfolio", "active"],
    )
    async def invest_info(
        self,
        ctx: Context,
    ):
        await self._render_active(ctx)

    @invest.command(
        name="list",
        description="List all available investment offers.",
        aliases=["offers"],
    )
    async def invest_list(
        self,
        ctx: Context,
    ):
        await self._render_offers(ctx)

    async def _render_offers(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        hot = await get_hot_pick(db)

        available = []
        for key, data in INVESTMENT_OPPORTUNITIES.items():
            entry = dict(data)
            entry.setdefault("risk_tier", "medium")
            available.append((key, entry))

        view = OffersView(ctx, available, hot)
        view.message = await ctx.send(view=view)

    async def _render_active(
        self,
        ctx: Context,
    ):
        active = await fetch_active_investments(self.bot.db, ctx.author.id)
        view = ActiveInvestmentsView(self, ctx, active)
        await view.build()
        view.message = await ctx.send(view=view)

    @invest.command(
        name="collect",
        description="Claim every matured investment in one shot.",
        aliases=["collectall"],
    )
    async def invest_collect(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        ready = await db.fetch(
            """
            SELECT * FROM economy.investments
            WHERE user_id = $1 AND NOT claimed AND end_time <= NOW()
            ORDER BY id
            """,
            ctx.author.id,
        )
        if not ready:
            return await ctx.neutral(await ctx.tr("cogs.eco.invest.none_matured"))

        em = Embed(color=COLORS.APPROVE)
        em.set_author(
            name=f"{ctx.author.display_name} · Investments collected",
            icon_url=ctx.author.display_avatar.url,
        )
        total = 0
        lines = []
        for row in ready:
            actual, failed = await do_claim_investment(db, row, ctx.author.id)
            total += actual
            tag = " *(partial)*" if failed else ""
            lines.append(f"`#{row['id']}` **{row['name']}** — {fmt_money(actual)}{tag}")
        em.title = await ctx.tr(
            "cogs.eco.invest_collect.title",
            count=len(ready),
            plural="s" if len(ready) != 1 else "",
        )
        em.description = "\n".join(lines)
        em.add_field(
            name=await ctx.tr("cogs.eco.invest.total_field"),
            value=f"```ansi\n\x1b[1;32m{fmt_money(total)}\x1b[0m\n```",
            inline=False,
        )
        await ctx.send(embed=em)

    @invest.command(
        name="buy",
        description="Buy into an investment.",
        brief="venture_capital",
    )
    async def invest_buy(
        self,
        ctx: Context,
        *,
        investment_type: str,
    ):
        await self._buy_investment(ctx, investment_type)

    async def _buy_investment(
        self,
        ctx: Context,
        raw_key: str,
    ):
        key = raw_key.strip().lower().replace(" ", "_")
        data = INVESTMENT_OPPORTUNITIES.get(key)
        if not data:
            for k, v in INVESTMENT_OPPORTUNITIES.items():
                if v["name"].lower() == raw_key.lower():
                    key = k
                    data = v
                    break
        if not data:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.invest.not_found",
                    item_key=raw_key,
                    prefix=ctx.prefix,
                )
            )

        db = self.bot.db
        risk_tier = data.get("risk_tier", "medium")
        risk_name = INVESTMENT_RISK_TIERS.get(risk_tier, {}).get("name", "Medium Risk")
        duration_days = max(1, data["duration"] // 86400)
        rate_str = per_hour_str(data["earnings"], data["duration"])
        ok = await self._confirm_spend(
            ctx,
            cost=data["cost"],
            title=f"Invest in {data['name']}",
            details=(
                f"**Risk:** {risk_name}\n"
                f"**Duration:** {duration_days}d\n"
                f"**Base payout:** {fmt_money(data['earnings'])} (~{rate_str})"
            ),
        )
        if not ok:
            return

        info = await do_buy_investment(db, ctx.author.id, key)
        if info is None:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.invest.insufficient_funds",
                    cost=fmt_money(data["cost"]),
                    name=data["name"],
                )
            )

        msg_parts = [f"Invested in **{data['name']}** for {fmt_money(data['cost'])}."]
        if info["hot_pick"]:
            msg_parts.append(await ctx.tr("cogs.eco.invest.hot_pick_bonus"))
        if info["compound"]:
            msg_parts.append(await ctx.tr("cogs.eco.invest.compound_bonus"))
        msg_parts.append(f"Matures <t:{int(info['end_time'].timestamp())}:R>.")
        await ctx.approve(" ".join(msg_parts))

    @invest.command(
        name="hot",
        description="Show today's hot-pick investment.",
    )
    async def invest_hot(
        self,
        ctx: Context,
    ):
        key = await get_hot_pick(self.bot.db)
        if not key:
            return await ctx.neutral(await ctx.tr("cogs.eco.invest.no_hot_pick"))
        data = INVESTMENT_OPPORTUNITIES.get(key)
        if not data:
            return await ctx.neutral(await ctx.tr("cogs.eco.invest.hot_unavailable"))
        boosted_earnings = int(data["earnings"] * (1 + HOT_PICK_BONUS))
        await ctx.neutral(
            await ctx.tr(
                "cogs.eco.invest_hot.display",
                name=data["name"],
                item_key=key,
                cost=fmt_money(data["cost"]),
                payout=fmt_money(boosted_earnings),
                bonus_pct=int(HOT_PICK_BONUS * 100),
            )
        )

    @invest.command(
        name="claim",
        description="Claim a matured investment by ID.",
        brief="42",
    )
    async def invest_claim(
        self,
        ctx: Context,
        investment_id: int,
    ):
        db = self.bot.db
        row = await db.fetchrow(
            "SELECT * FROM economy.investments WHERE id = $1 AND user_id = $2",
            investment_id,
            ctx.author.id,
        )
        if not row:
            return await ctx.warn(await ctx.tr("cogs.eco.invest.doesnt_exist"))
        if row["claimed"]:
            return await ctx.warn(await ctx.tr("cogs.eco.invest.already_claimed"))
        end_time = row["end_time"]
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=timezone.utc)
        if end_time > datetime.now(timezone.utc):
            return await ctx.warn(
                await ctx.tr("cogs.eco.invest.not_mature", ready_at=int(end_time.timestamp()))
            )
        actual, failed = await do_claim_investment(db, row, ctx.author.id)
        tag = " *(partial — risk roll failed)*" if failed else ""
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.invest_claim.success",
                name=row["name"],
                amount=fmt_money(actual),
            )
            + tag
        )

    @invest.command(
        name="withdraw",
        description=f"Withdraw an investment early (keeps {int((1 - EARLY_WITHDRAW_PENALTY) * 100)}% of cost).",
        brief="42",
    )
    async def invest_withdraw(
        self,
        ctx: Context,
        investment_id: int,
    ):
        db = self.bot.db
        row = await db.fetchrow(
            "SELECT * FROM economy.investments WHERE id = $1 AND user_id = $2",
            investment_id,
            ctx.author.id,
        )
        if not row or row["claimed"]:
            return await ctx.warn(await ctx.tr("cogs.eco.invest.not_found_or_done"))
        end_time = row["end_time"]
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=timezone.utc)
        if end_time <= datetime.now(timezone.utc):
            return await ctx.warn(await ctx.tr("cogs.eco.invest.already_matured"))
        refund = await do_withdraw_investment(db, row, ctx.author.id)
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.invest_withdraw.success",
                name=row["name"],
                refund=fmt_money(refund),
            )
        )

    async def _do_claim_investment(
        self,
        interaction: discord.Interaction,
        inv_id: int,
        view: ActiveInvestmentsView,
    ):
        db = self.bot.db
        row = await db.fetchrow(
            "SELECT * FROM economy.investments WHERE id = $1 AND user_id = $2",
            inv_id,
            interaction.user.id,
        )
        if not row or row["claimed"]:
            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            return await interaction.response.send_message(
                await tr("cogs.eco.invest.not_found_claimed", locale=locale),
                ephemeral=True,
            )
        end_time = row["end_time"]
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=timezone.utc)
        if end_time > datetime.now(timezone.utc):
            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            return await interaction.response.send_message(
                await tr("cogs.eco.invest.hasnt_matured", locale=locale),
                ephemeral=True,
            )
        await do_claim_investment(db, row, interaction.user.id)
        await self._refresh_active_view(view)
        await interaction.response.edit_message(view=view)

    async def _do_withdraw_investment(
        self,
        interaction: discord.Interaction,
        inv_id: int,
        view: ActiveInvestmentsView,
    ):
        db = self.bot.db
        row = await db.fetchrow(
            "SELECT * FROM economy.investments WHERE id = $1 AND user_id = $2",
            inv_id,
            interaction.user.id,
        )
        if not row or row["claimed"]:
            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            return await interaction.response.send_message(
                await tr("cogs.eco.invest.not_found_or_done", locale=locale),
                ephemeral=True,
            )
        end_time = row["end_time"]
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=timezone.utc)
        if end_time <= datetime.now(timezone.utc):
            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            return await interaction.response.send_message(
                await tr("cogs.eco.invest.already_matured", locale=locale),
                ephemeral=True,
            )
        await do_withdraw_investment(db, row, interaction.user.id)
        await self._refresh_active_view(view)
        await interaction.response.edit_message(view=view)

    async def _refresh_active_view(
        self,
        view: ActiveInvestmentsView,
    ):
        view.active = await fetch_active_investments(self.bot.db, view.ctx.author.id)
        if view.index >= view.total_pages:
            view.index = max(0, view.total_pages - 1)
        await view.build()

    @hybrid_group(
        name="business",
        aliases=["biz"],
        description="Run your business empire.",
        invoke_without_command=True,
    )
    async def business(
        self,
        ctx: Context,
    ):
        await self._render_business_list(ctx)

    @business.command(
        name="list",
        description="List businesses you can buy.",
    )
    async def business_list(
        self,
        ctx: Context,
    ):
        await self._render_business_list(ctx)

    async def _render_business_list(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        rows = await db.fetch(
            "SELECT business_id FROM economy.businesses WHERE user_id = $1",
            ctx.author.id,
        )
        owned = {r["business_id"] for r in rows}
        view = BusinessListView(self, ctx, owned)
        await view.build()
        view.message = await ctx.send(view=view)

    @business.command(
        name="buy",
        description="Buy a specific business by name.",
        brief="bakery",
    )
    async def business_buy(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        key = self._resolve_business_key(name)
        if not key:
            return await ctx.warn(await ctx.tr("cogs.eco.business.not_found", name=name))
        data = BUSINESSES[key]
        db = self.bot.db
        exists = await db.fetchval(
            "SELECT 1 FROM economy.businesses WHERE user_id = $1 AND business_id = $2",
            ctx.author.id,
            key,
        )
        if exists:
            return await ctx.warn(await ctx.tr("cogs.eco.business.already_own"))

        ok = await self._confirm_spend(
            ctx,
            cost=data["cost"],
            title=f"Buy {data['name']} {data['emoji']}",
            details=f"Earns **{fmt_money(data['earnings'])}/h** at base tier.",
        )
        if not ok:
            return

        if not await remove_currency(db, ctx.author.id, data["cost"]):
            return await ctx.warn(
                await ctx.tr("cogs.eco.business.insufficient_funds", cost=fmt_money(data["cost"]))
            )
        await db.execute(
            "INSERT INTO economy.businesses (user_id, business_id) VALUES ($1, $2)",
            ctx.author.id,
            key,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.business_buy.success",
                name=data["name"],
                emoji=data["emoji"],
                cost=fmt_money(data["cost"]),
            )
        )

    @business.command(
        name="sell",
        description="Sell a business (50% refund).",
        brief="bakery",
    )
    async def business_sell(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        key = self._resolve_business_key(name)
        if not key:
            return await ctx.warn(await ctx.tr("cogs.eco.business.not_found", name=name))
        db = self.bot.db
        exists = await db.fetchval(
            "SELECT 1 FROM economy.businesses WHERE user_id = $1 AND business_id = $2",
            ctx.author.id,
            key,
        )
        if not exists:
            return await ctx.warn(await ctx.tr("cogs.eco.business.not_owned"))
        data = BUSINESSES[key]
        refund = data["cost"] // 2
        await db.execute(
            "DELETE FROM economy.businesses WHERE user_id = $1 AND business_id = $2",
            ctx.author.id,
            key,
        )
        await db.execute(
            "DELETE FROM economy.business_tiers WHERE user_id = $1 AND business_id = $2",
            ctx.author.id,
            key,
        )
        await db.execute(
            "DELETE FROM economy.business_managers WHERE owner_id = $1 AND business_id = $2",
            ctx.author.id,
            key,
        )
        await add_currency(db, ctx.author.id, refund)
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.business_sell.success",
                name=data["name"],
                refund=fmt_money(refund),
            )
        )

    @business.command(
        name="info",
        description="Show info on one of your businesses.",
        brief="bakery",
    )
    async def business_info(
        self,
        ctx: Context,
        *,
        name: Optional[str] = None,
    ):
        db = self.bot.db
        owned = await db.fetch(
            "SELECT * FROM economy.businesses WHERE user_id = $1",
            ctx.author.id,
        )
        if not owned:
            return await ctx.warn(await ctx.tr("cogs.eco.business.none_owned"))
        if name:
            key = self._resolve_business_key(name)
            row = next((r for r in owned if r["business_id"] == key), None)
            if not row:
                return await ctx.warn(await ctx.tr("cogs.eco.business.not_owned_one"))
        else:
            if len(owned) != 1:
                return await ctx.warn(await ctx.tr("cogs.eco.business.multiple_owned"))
            row = owned[0]

        key = row["business_id"]
        data = BUSINESSES[key]
        tier = await get_business_tier(db, ctx.author.id, key)
        boosted_earnings = business_tier_earnings(key, tier)
        next_cost = business_tier_cost(key, tier)

        last = row["last_collected"]
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600
        accrued = int(hours * boosted_earnings)

        managers = await get_business_managers(db, ctx.author.id, key)
        owned_set = {r["business_id"] for r in owned}
        synergy_bonus = compute_synergy_bonus(owned_set)
        synergies = matched_synergies(owned_set)
        last_unix = int(last.timestamp())
        is_max = tier >= BUSINESS_MAX_TIER

        E = EMOJIS.ECONOMY
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=f"{ctx.author.display_name}'s {data['name'].lower()}",
            icon_url=ctx.author.display_avatar.url,
        )
        em.title = f"{data['emoji']} {data['name']} · Tier {tier}/{BUSINESS_MAX_TIER}"
        em.description = f"Last collected <t:{last_unix}:R>. " + await ctx.tr(
            "cogs.eco.business_info.description",
            prefix=ctx.prefix,
            item_key=key,
        )

        em.add_field(
            name=f"{E.GAMBLING_CHART or '📊'} Tier",
            value=f"```\nTier {tier} / {BUSINESS_MAX_TIER}\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.GAMBLING_TREND or '📈'} Earnings",
            value=f"```ansi\n\x1b[1;32m{fmt_money(boosted_earnings)}/h\x1b[0m\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.CASH or '💵'} Accrued",
            value=f"```ansi\n\x1b[1;32m{fmt_money(accrued)}\x1b[0m\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.SHARE or '📊'} Base earnings",
            value=f"```\n{fmt_money(data['earnings'])}/h\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.BANK or '🏦'} Bought for",
            value=f"```\n{fmt_money(data['cost'])}\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.GAMBLING_COIN or '💰'} Next upgrade",
            value=(f"```\n{fmt_money(next_cost)}\n```" if not is_max else "```\nMAX TIER\n```"),
            inline=True,
        )

        if synergy_bonus > 0:
            syn_lines = [f"• **{s['name']}** — +{int(s['bonus'] * 100)}%" for s in synergies]
            em.add_field(
                name=f"✨ Synergy bonus (+{int(synergy_bonus * 100)}%)",
                value="\n".join(syn_lines),
                inline=False,
            )

        if managers:
            mgr_lines = "\n".join(
                f"• <@{m['manager_id']}> — **{m['commission_pct']}%** commission" for m in managers
            )
            em.add_field(
                name=f"👥 Managers ({len(managers)})",
                value=mgr_lines,
                inline=False,
            )

        em.set_footer(text=f"Owned business · {len(owned)} total")
        await ctx.send(embed=em)

    @business.command(
        name="upgrade",
        description="Upgrade a business tier (boosts earnings).",
        brief="bakery",
    )
    async def business_upgrade(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        key = self._resolve_business_key(name)
        if not key:
            return await ctx.warn(await ctx.tr("cogs.eco.business.not_found_short"))
        db = self.bot.db
        owns = await db.fetchval(
            "SELECT 1 FROM economy.businesses WHERE user_id = $1 AND business_id = $2",
            ctx.author.id,
            key,
        )
        if not owns:
            return await ctx.warn(await ctx.tr("cogs.eco.business.not_owned"))
        cur = await get_business_tier(db, ctx.author.id, key)
        if cur >= BUSINESS_MAX_TIER:
            return await ctx.warn(
                await ctx.tr("cogs.eco.business_upgrade.already_max", max_tier=BUSINESS_MAX_TIER)
            )
        cost = business_tier_cost(key, cur)
        new_earn_preview = business_tier_earnings(key, cur + 1)
        cur_earn = business_tier_earnings(key, cur)

        ok = await self._confirm_spend(
            ctx,
            cost=cost,
            title=f"Upgrade {BUSINESSES[key]['name']} to tier {cur + 1}",
            details=(f"**Earnings:** {fmt_money(cur_earn)}/h → {fmt_money(new_earn_preview)}/h"),
        )
        if not ok:
            return

        if not await remove_currency(db, ctx.author.id, cost):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.business_upgrade.insufficient_funds",
                    cost=fmt_money(cost),
                    tier=cur + 1,
                )
            )
        new_tier = await upgrade_business_tier(db, ctx.author.id, key)
        new_earn = business_tier_earnings(key, new_tier)
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.business_upgrade.success",
                name=BUSINESSES[key]["name"],
                tier=new_tier,
                cost=fmt_money(cost),
                rate=fmt_money(new_earn),
            )
        )

    @business.command(
        name="hire",
        description="Hire a friend as manager for a business.",
        brief="@wanderer 10 lemonade stand",
    )
    async def business_hire(
        self,
        ctx: Context,
        member: discord.Member,
        commission: commands.Greedy[int] = None,
        *,
        business_name: str,
    ):
        if isinstance(commission, list):
            pct = commission[0] if commission else 10
        else:
            pct = commission if commission is not None else 10

        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.eco.business_hire.no_bot"))
        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.business_hire.no_self"))
        if pct < 1 or pct > 25:
            return await ctx.warn(await ctx.tr("cogs.eco.business_hire.invalid_commission"))
        key = self._resolve_business_key(business_name)
        if not key:
            return await ctx.warn(await ctx.tr("cogs.eco.business.not_found", name=business_name))
        db = self.bot.db
        owns = await db.fetchval(
            "SELECT 1 FROM economy.businesses WHERE user_id = $1 AND business_id = $2",
            ctx.author.id,
            key,
        )
        if not owns:
            return await ctx.warn(await ctx.tr("cogs.eco.business_hire.not_owned"))

        existing = await db.fetchval(
            """
            SELECT 1 FROM economy.business_managers
            WHERE owner_id = $1 AND business_id = $2 AND manager_id = $3
            """,
            ctx.author.id,
            key,
            member.id,
        )
        if existing:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.business_hire.already_manager",
                    member_mention=member.mention,
                    business_name=BUSINESSES[key]["name"],
                )
            )

        await ensure_account(db, member.id)

        data = BUSINESSES[key]
        offer_em = Embed(color=COLORS.NEUTRAL)
        offer_em.set_author(
            name=f"{ctx.author.display_name} → {member.display_name}",
            icon_url=ctx.author.display_avatar.url,
        )
        offer_em.title = f"{data['emoji']} Manager offer · {data['name']}"
        offer_em.description = await ctx.tr(
            "cogs.eco.business_hire.offer_desc",
            member_mention=member.mention,
            author_mention=ctx.author.mention,
            business_name=data["name"],
            emoji=data["emoji"],
            pct=pct,
        )
        offer_em.add_field(
            name=await ctx.tr("cogs.eco.business_hire.business_field"),
            value=f"```\n{data['name']}\n```",
            inline=True,
        )
        offer_em.add_field(
            name=await ctx.tr("cogs.eco.business_hire.commission_field"),
            value=f"```\n{pct}%\n```",
            inline=True,
        )
        offer_em.add_field(
            name=await ctx.tr("cogs.eco.business_hire.rate_field"),
            value=f"```\n{fmt_money(data['earnings'])}/h\n```",
            inline=True,
        )
        offer_em.set_footer(text=await ctx.tr("cogs.eco.business_hire.expires"))

        view = ManagerOfferView(
            ctx.author,
            member,
            labels={
                "accept": await ctx.tr("cogs.eco.manager_offer.accept_button"),
                "decline": await ctx.tr("cogs.eco.manager_offer.decline_button"),
            },
        )
        msg = await ctx.send(content=member.mention, embed=offer_em, view=view)
        view.message = msg
        await view.wait()

        if view.value is None:
            offer_em.color = COLORS.WARN
            offer_em.title = f"{data['emoji']} " + await ctx.tr(
                "cogs.eco.business_hire.expired_title",
                business_name=data["name"],
            )
            try:
                await msg.edit(content=None, embed=offer_em, view=view)
            except Exception:
                pass
            return

        if view.value is False:
            offer_em.color = COLORS.DENY
            offer_em.title = f"{data['emoji']} " + await ctx.tr(
                "cogs.eco.business_hire.declined_title",
                business_name=data["name"],
            )
            offer_em.description = await ctx.tr(
                "cogs.eco.business_hire.declined_desc",
                member_mention=member.mention,
                business_name=data["name"],
            )
            try:
                await msg.edit(content=None, embed=offer_em, view=view)
            except Exception:
                pass
            return

        await hire_business_manager(
            db,
            owner_id=ctx.author.id,
            business_id=key,
            manager_id=member.id,
            commission=pct,
        )
        await update_quest_progress(db, ctx.author.id, "manager_hired")
        offer_em.color = COLORS.APPROVE
        offer_em.title = f"{data['emoji']} " + await ctx.tr(
            "cogs.eco.business_hire.accepted_title",
            business_name=data["name"],
        )
        offer_em.description = await ctx.tr(
            "cogs.eco.business_hire.accepted_desc",
            member_mention=member.mention,
            business_name=data["name"],
            pct=pct,
        )
        try:
            await msg.edit(content=None, embed=offer_em, view=view)
        except Exception:
            pass

    @business.command(
        name="fire",
        description="Fire a manager from a business.",
        brief="@wanderer bakery",
    )
    async def business_fire(
        self,
        ctx: Context,
        member: discord.Member,
        *,
        business_name: str,
    ):
        key = self._resolve_business_key(business_name)
        if not key:
            return await ctx.warn(await ctx.tr("cogs.eco.business.not_found", name=business_name))
        ok = await fire_business_manager(self.bot.db, ctx.author.id, key, member.id)
        if not ok:
            return await ctx.warn(await ctx.tr("cogs.eco.business_fire.not_manager"))
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.business_fire.success",
                member_mention=member.mention,
                business_name=BUSINESSES[key]["name"],
            )
        )

    @business.command(
        name="collect",
        description="Manager: collect a business you manage for someone else.",
        brief="@wanderer lemonade stand",
    )
    async def business_collect(
        self,
        ctx: Context,
        owner: discord.Member,
        *,
        business_name: str,
    ):
        key = self._resolve_business_key(business_name)
        if not key:
            return await ctx.warn(await ctx.tr("cogs.eco.business.not_found", name=business_name))
        db = self.bot.db
        link = await db.fetchrow(
            """
            SELECT commission_pct FROM economy.business_managers
            WHERE owner_id = $1 AND business_id = $2 AND manager_id = $3
            """,
            owner.id,
            key,
            ctx.author.id,
        )
        if not link:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.business_collect.not_manager",
                    owner_mention=owner.mention,
                    business_name=BUSINESSES[key]["name"],
                )
            )
        biz_row = await db.fetchrow(
            "SELECT * FROM economy.businesses WHERE user_id = $1 AND business_id = $2",
            owner.id,
            key,
        )
        if not biz_row:
            return await ctx.warn(await ctx.tr("cogs.eco.business_collect.no_business"))

        last = biz_row["last_collected"]
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600
        tier = await get_business_tier(db, owner.id, key)
        hourly = business_tier_earnings(key, tier)
        base_earn = int(hours * hourly)
        if base_earn <= 0:
            return await ctx.warn(await ctx.tr("cogs.eco.business_collect.nothing_accrued"))

        owned_set = set()
        for r in await db.fetch(
            "SELECT business_id FROM economy.businesses WHERE user_id = $1",
            owner.id,
        ):
            owned_set.add(r["business_id"])
        synergy_bonus = compute_synergy_bonus(owned_set)

        event_multi, event_msgs = await consume_business_event(db, owner.id, key)
        rolled_event = await maybe_roll_business_event(db, owner.id, key)

        gross = int(base_earn * (1.0 + synergy_bonus) * event_multi)
        commission = int(gross * (link["commission_pct"] / 100))
        owner_share = gross - commission

        if commission > 0:
            await add_currency(db, ctx.author.id, commission)
            await db.execute(
                """
                INSERT INTO economy.transactions (user_id, type, amount, currency, description)
                VALUES ($1, 'biz_commission', $2, 'aura', $3)
                """,
                ctx.author.id,
                commission,
                f"manager collect from {owner.id}'s {BUSINESSES[key]['name']}",
            )
        if owner_share > 0:
            await add_currency(db, owner.id, owner_share)
            await db.execute(
                """
                INSERT INTO economy.transactions (user_id, type, amount, currency, description)
                VALUES ($1, 'business', $2, 'aura', $3)
                """,
                owner.id,
                owner_share,
                f"manager-triggered collect by {ctx.author.id} ({BUSINESSES[key]['name']})",
            )
        await db.execute(
            "UPDATE economy.businesses SET last_collected = NOW() WHERE id = $1",
            biz_row["id"],
        )

        em = Embed(color=COLORS.APPROVE)
        em.set_author(
            name=f"{ctx.author.display_name} collected for {owner.display_name}",
            icon_url=ctx.author.display_avatar.url,
        )
        em.description = (
            f"**{BUSINESSES[key]['name']}** {BUSINESSES[key]['emoji']} (Tier {tier})\n"
            f"Gross: **{fmt_money(gross)}**\n"
            f"→ {ctx.author.mention} commission ({link['commission_pct']}%): **{fmt_money(commission)}**\n"
            f"→ {owner.mention} owner share: **{fmt_money(owner_share)}**"
        )
        if event_msgs:
            em.add_field(
                name="Events",
                value="\n".join(f"-# {m}" for m in event_msgs),
                inline=False,
            )
        if rolled_event:
            em.add_field(
                name="New event",
                value=rolled_event["message"],
                inline=False,
            )
        await ctx.send(embed=em)

    @business.command(
        name="managers",
        description="List managers across your businesses.",
    )
    async def business_managers(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        rows = await db.fetch(
            """
            SELECT business_id, manager_id, commission_pct, hired_at
            FROM economy.business_managers
            WHERE owner_id = $1
            ORDER BY business_id, hired_at
            """,
            ctx.author.id,
        )
        if not rows:
            em = Embed(color=COLORS.NEUTRAL)
            em.set_author(
                name=f"{ctx.author.display_name}'s managers",
                icon_url=ctx.author.display_avatar.url,
            )
            em.description = await ctx.tr(
                "cogs.eco.business_managers.none",
                prefix=ctx.prefix,
            )
            return await ctx.send(embed=em)

        per_biz: dict[str, list] = {}
        for r in rows:
            per_biz.setdefault(r["business_id"], []).append(r)

        biz_rows = await db.fetch(
            """
            SELECT business_id, last_collected
            FROM economy.businesses
            WHERE user_id = $1
            """,
            ctx.author.id,
        )
        last_collected_map: dict[str, datetime] = {}
        for r in biz_rows:
            ts = r["last_collected"]
            if ts and ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            last_collected_map[r["business_id"]] = ts

        owned_keys = set(last_collected_map.keys())
        synergy = compute_synergy_bonus(owned_keys)
        synergy_factor = 1.0 + synergy

        total_paid_out = int(
            await db.fetchval(
                """
            SELECT COALESCE(SUM(amount), 0)
            FROM economy.transactions
            WHERE type = 'biz_commission'
              AND description LIKE '%' || $1::TEXT || '%'
            """,
                str(ctx.author.id),
            )
            or 0
        )

        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=f"{ctx.author.display_name}'s managers",
            icon_url=ctx.author.display_avatar.url,
        )
        total_managers = len(rows)
        em.description = await ctx.tr(
            "cogs.eco.business_managers.description",
            manager_count=total_managers,
            business_count=len(per_biz),
            manager_plural="s" if total_managers != 1 else "",
            business_plural="es" if len(per_biz) != 1 else "",
        )

        now = datetime.now(timezone.utc)
        E = EMOJIS.ECONOMY
        for key, mgrs in per_biz.items():
            data = BUSINESSES.get(key)
            if not data:
                continue
            tier = await get_business_tier(db, ctx.author.id, key)
            hourly = business_tier_earnings(key, tier)
            last = last_collected_map.get(key)
            accrued_gross = 0
            if last:
                hours = (now - last).total_seconds() / 3600
                accrued_gross = int(hours * hourly * synergy_factor)

            lines = []
            for m in mgrs:
                hired_unix = (
                    int(m["hired_at"].replace(tzinfo=timezone.utc).timestamp())
                    if m["hired_at"].tzinfo is None
                    else int(m["hired_at"].timestamp())
                )
                pending_cut = int(accrued_gross * (m["commission_pct"] / 100))
                lines.append(
                    f"• <@{m['manager_id']}> — **{m['commission_pct']}%** · "
                    f"hired <t:{hired_unix}:R> · "
                    f"pending **{fmt_money(pending_cut)}**"
                )
            field_value = (
                f"-# Tier {tier} · {fmt_money(hourly)}/h base · "
                f"~{fmt_money(accrued_gross)} accrued\n" + "\n".join(lines)
            )
            em.add_field(
                name=f"{data['emoji']} {data['name']}",
                value=field_value,
                inline=False,
            )

        em.set_footer(text=f"Total commission paid out all-time: ${total_paid_out:,}")
        await ctx.send(embed=em)

    def _resolve_business_key(
        self,
        raw: str,
    ) -> Optional[str]:
        n = raw.strip().lower().replace(" ", "_")
        if n in BUSINESSES:
            return n
        for k, v in BUSINESSES.items():
            if v["name"].lower() == raw.lower():
                return k
        return None

    @command(
        name="collectall",
        aliases=["collect"],
        description="Collect all pending income.",
    )
    async def collectall(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        before = await get_balance(db, ctx.author.id)
        before_wallet = int(before["wallet"])

        total = 0
        breakdown: list = []
        events: list = []

        pending_work = int(
            await db.fetchval(
                "SELECT pending_salary FROM economy.users WHERE user_id = $1",
                ctx.author.id,
            )
            or 0
        )
        if pending_work > 0:
            await db.execute(
                "UPDATE economy.users SET pending_salary = 0 WHERE user_id = $1",
                ctx.author.id,
            )
            total += pending_work
            breakdown.append((EMOJIS.ECONOMY.WORK or "💼", "Work salary", pending_work, None))

        lab_row = await db.fetchrow(
            "SELECT * FROM economy.labs WHERE user_id = $1",
            ctx.author.id,
        )
        if lab_row:
            last = lab_row["last_collected"]
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600

            energy = int(lab_row.get("energy", 0))
            max_hours = energy / 100.0
            actual_hours = min(hours, max_hours)

            boost = await _user_lab_boost(self.bot, ctx.author.id)
            rate = _lab_rate(int(lab_row["ampoules"]), int(lab_row["upgrade_level"]), boost=boost)

            lab_amt = int(rate * actual_hours)

            overdrive_until = lab_row.get("overdrive_until")
            if overdrive_until:
                if overdrive_until.tzinfo is None:
                    overdrive_until = overdrive_until.replace(tzinfo=timezone.utc)
                if overdrive_until > datetime.now(timezone.utc):
                    lab_amt *= 2

            lab_amt = min(lab_amt, LAB_CONFIG.get("max_lab_value", 1_000_000))
            if lab_amt > 0:
                consumed = int(actual_hours * 100)
                new_energy = max(0, energy - consumed)
                await db.execute(
                    "UPDATE economy.labs SET last_collected = NOW(), energy = $1 WHERE user_id = $2",
                    new_energy,
                    ctx.author.id,
                )
                total += lab_amt
                breakdown.append((EMOJIS.ECONOMY.LAB or "🧪", "Lab", lab_amt, f"{rate:,}/h"))

        ready_inv = await db.fetch(
            """
            SELECT * FROM economy.investments
            WHERE user_id = $1 AND NOT claimed AND end_time <= NOW()
            """,
            ctx.author.id,
        )
        if ready_inv:
            inv_total = 0
            for inv in ready_inv:
                payout_factor = float(inv["payout_factor"]) if inv["payout_factor"] else 1.0
                base = int(inv["earnings"])
                actual = int(base * payout_factor)
                risk_tier = inv["risk_tier"] if inv["risk_tier"] else "medium"
                risk = INVESTMENT_RISK_TIERS.get(risk_tier, INVESTMENT_RISK_TIERS["medium"])
                if random.random() < float(risk.get("fail_chance", 0.0)):
                    actual = int(actual * float(risk.get("fail_payout", 0.5)))
                inv_total += actual
                await db.execute(
                    "UPDATE economy.investments SET claimed = TRUE WHERE id = $1",
                    inv["id"],
                )
            if inv_total > 0:
                total += inv_total
                breakdown.append(
                    (
                        EMOJIS.ECONOMY.INVESTMENT or "📈",
                        "Investments",
                        inv_total,
                        f"{len(ready_inv)} matured",
                    )
                )

        owned_business_rows = await db.fetch(
            "SELECT * FROM economy.businesses WHERE user_id = $1",
            ctx.author.id,
        )
        if owned_business_rows:
            owned_set = {r["business_id"] for r in owned_business_rows}
            synergy_bonus = compute_synergy_bonus(owned_set)
            biz_total_owner = 0
            for r in owned_business_rows:
                key = r["business_id"]
                last = r["last_collected"]
                if last.tzinfo is None:
                    last = last.replace(tzinfo=timezone.utc)
                hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600
                tier = await get_business_tier(db, ctx.author.id, key)
                hourly = business_tier_earnings(key, tier)
                base_earn = int(hours * hourly)
                if base_earn <= 0:
                    continue

                event_multi, event_msgs = await consume_business_event(db, ctx.author.id, key)
                events.extend(event_msgs)

                rolled_event = await maybe_roll_business_event(db, ctx.author.id, key)
                if rolled_event:
                    events.append(rolled_event["message"])

                gross = int(base_earn * (1.0 + synergy_bonus) * event_multi)
                managers = await get_business_managers(db, ctx.author.id, key)
                owner_share = gross
                for m in managers:
                    cut = int(gross * (m["commission_pct"] / 100))
                    if cut > 0:
                        await add_currency(db, m["manager_id"], cut)
                        await db.execute(
                            """
                            INSERT INTO economy.transactions (user_id, type, amount, currency, description)
                            VALUES ($1, 'biz_commission', $2, 'aura', $3)
                            """,
                            m["manager_id"],
                            cut,
                            f"manager cut from {ctx.author.id}'s {BUSINESSES[key]['name']}",
                        )
                        owner_share -= cut

                if owner_share > 0:
                    biz_total_owner += owner_share
                    await db.execute(
                        (
                            "INSERT INTO economy.transactions"
                            " (user_id, type, amount, currency, description)"
                            " VALUES ($1, 'business', $2, 'aura', $3)"
                        ),
                        ctx.author.id,
                        owner_share,
                        (f"business collect ({BUSINESSES[key]['name']})"),
                    )
                await db.execute(
                    "UPDATE economy.businesses SET last_collected = NOW() WHERE id = $1",
                    r["id"],
                )
                await update_quest_progress(db, ctx.author.id, "business_collect")

            if biz_total_owner > 0:
                total += biz_total_owner
                extra = None
                if synergy_bonus > 0:
                    extra = f"+{int(synergy_bonus * 100)}% synergy"
                breakdown.append(
                    (
                        EMOJIS.ECONOMY.BUSINESS or "🏢",
                        "Businesses",
                        biz_total_owner,
                        extra,
                    )
                )

        if total > 0:
            await add_currency(db, ctx.author.id, total)
            await update_quest_progress(db, ctx.author.id, "earn", total)
            try:
                await check_balance_milestones(
                    db, ctx.author.id, notify_channel=ctx.channel, ctx=ctx
                )
            except Exception:
                pass

        after = await get_balance(db, ctx.author.id)
        view = CollectReceiptView(
            ctx,
            breakdown=breakdown,
            total=total,
            before_wallet=before_wallet,
            after_wallet=int(after["wallet"]),
            events=events,
            empty_text=await ctx.tr("cogs.eco.collect_receipt.empty"),
        )
        await ctx.send(view=view)
