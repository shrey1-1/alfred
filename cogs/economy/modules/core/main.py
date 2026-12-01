# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import re

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin
from cogs.economy.modules.companies.helpers import get_company_for_user
from bot.slug.compat import tr, resolve_locale

BANK_UPGRADE_MIN = 25_000
BANK_UPGRADE_MAX_PER_PURCHASE = 5_000_000
BANK_UPGRADE_RATE = 1.5
BANK_MAX_CAP = 1_000_000_000


class BankConnectConfirmView(ui.View):
    def __init__(
        self, requester: discord.Member, target: discord.Member, labels: Optional[dict] = None
    ):
        super().__init__(timeout=120)
        self.requester = requester
        self.target = target
        self.value: Optional[bool] = None
        self.message: Optional[discord.Message] = None
        if labels:
            for child in self.children:
                if isinstance(child, ui.Button):
                    if child.label == "Accept":
                        child.label = labels.get("accept", "Accept")
                    elif child.label == "Decline":
                        child.label = labels.get("decline", "Decline")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.target.id:
            locale = await resolve_locale(
                interaction.client,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            await interaction.response.send_message(
                await tr("cogs.eco.core.bank_connect_wrong_user", locale=locale), ephemeral=True
            )
            return False
        return True

    @ui.button(label="Accept", style=ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, _: ui.Button):
        self.value = True
        for child in self.children:
            child.disabled = True
        await interaction.response.defer()
        self.stop()

    @ui.button(label="Decline", style=ButtonStyle.danger)
    async def decline(self, interaction: discord.Interaction, _: ui.Button):
        self.value = False
        for child in self.children:
            child.disabled = True
        await interaction.response.defer()
        self.stop()


class PayConfirmView(ui.View):
    def __init__(
        self,
        sender: discord.Member,
        recipient: discord.Member,
        amount: int,
        labels: Optional[dict] = None,
    ):
        super().__init__(timeout=60)
        self.sender = sender
        self.recipient = recipient
        self.amount = amount
        self.value: Optional[bool] = None
        self.message: Optional[discord.Message] = None
        if labels:
            for child in self.children:
                if isinstance(child, ui.Button):
                    if child.label == "Accept":
                        child.label = labels.get("accept", "Accept")
                    elif child.label == "Decline":
                        child.label = labels.get("decline", "Decline")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.recipient.id:
            locale = await resolve_locale(
                interaction.client,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            await interaction.response.send_message(
                await tr("cogs.eco.core.pay_confirm_wrong_user", locale=locale), ephemeral=True
            )
            return False
        return True

    @ui.button(label="Accept", style=ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, _: ui.Button):
        self.value = True
        for child in self.children:
            child.disabled = True
        await interaction.response.defer()
        self.stop()

    @ui.button(label="Decline", style=ButtonStyle.danger)
    async def decline(self, interaction: discord.Interaction, _: ui.Button):
        self.value = False
        for child in self.children:
            child.disabled = True
        await interaction.response.defer()
        self.stop()


class BankConnectionsView(ui.LayoutView):
    PER_PAGE = 5

    def __init__(self, ctx: Context, connections: list):
        super().__init__(timeout=180)
        self.ctx = ctx
        self.bot = ctx.bot
        self.connections = connections
        self.index = 0
        self.message: Optional[discord.Message] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            await interaction.response.send_message(
                await tr("cogs.eco.core.view_not_yours", locale=locale), ephemeral=True
            )
            return False
        return True

    @property
    def total_pages(self) -> int:
        return max(1, (len(self.connections) + self.PER_PAGE - 1) // self.PER_PAGE)

    async def _resolve_user(self, user_id: int):
        user = self.bot.get_user(user_id)
        if user is None:
            try:
                user = await self.bot.fetch_user(user_id)
            except Exception:
                return None
        return user

    async def _pair_counts(self, friend_id: int) -> tuple[int, int]:
        db = self.bot.db
        my_id = self.ctx.author.id
        today = await db.fetchval(
            """
            SELECT COUNT(*) FROM economy.transactions
            WHERE type = 'send'
              AND created_at >= date_trunc('day', NOW())
              AND ((user_id = $1 AND counterparty_id = $2)
                OR (user_id = $2 AND counterparty_id = $1))
            """,
            my_id,
            friend_id,
        )
        all_time = await db.fetchval(
            """
            SELECT COUNT(*) FROM economy.transactions
            WHERE type = 'send'
              AND ((user_id = $1 AND counterparty_id = $2)
                OR (user_id = $2 AND counterparty_id = $1))
            """,
            my_id,
            friend_id,
        )
        return int(today or 0), int(all_time or 0)

    async def build(self):
        self.clear_items()
        start = self.index * self.PER_PAGE
        page = self.connections[start : start + self.PER_PAGE]

        locale = await resolve_locale(
            self.bot,
            user_id=self.ctx.author.id,
            guild_id=self.ctx.guild.id if self.ctx.guild else None,
        )
        connection_count = len(self.connections)
        header_sub = await tr(
            "cogs.eco.core.bank_connections_header",
            locale=locale,
            connection_count=connection_count,
            plural="s" if connection_count != 1 else "",
            page=self.index + 1,
            total_pages=self.total_pages,
        )
        header_title = await tr("cogs.eco.core.bank_connections_title", locale=locale)
        header = ui.TextDisplay(
            f"### {EMOJIS.ECONOMY.BANK or '🏦'} {header_title}\n-# {header_sub}"
        )
        container_items: list = [header, ui.Separator()]

        for conn in page:
            friend_id = (
                conn["friend_id"] if conn["user_id"] == self.ctx.author.id else conn["user_id"]
            )
            user = await self._resolve_user(friend_id)
            display_name = user.display_name if user else f"User {friend_id}"
            avatar_url = str(user.display_avatar.url) if user else None
            connected_unix = int(conn["created_at"].timestamp()) if conn.get("created_at") else None
            today, all_time = await self._pair_counts(friend_id)

            text_lines = [f"### {display_name}"]
            if connected_unix:
                text_lines.append(
                    await tr(
                        "cogs.eco.core.bank_connection_connected",
                        locale=locale,
                        connected_unix=connected_unix,
                    )
                )
            text_lines.append(
                await tr(
                    "cogs.eco.core.bank_connection_stats",
                    locale=locale,
                    today=today,
                    all_time=all_time,
                )
            )
            text = "\n".join(text_lines)

            if avatar_url:
                section = ui.Section(
                    ui.TextDisplay(text),
                    accessory=ui.Thumbnail(media=discord.UnfurledMediaItem(url=avatar_url)),
                )
                container_items.append(section)
            else:
                container_items.append(ui.TextDisplay(text))
            container_items.append(ui.Separator())

        if container_items and isinstance(container_items[-1], ui.Separator):
            container_items.pop()

        container = ui.Container(*container_items, accent_colour=COLORS.NEUTRAL)

        if self.total_pages > 1:
            row = ui.ActionRow(
                self._nav_button(EMOJIS.PAGINATOR.LEFT or "⬅", -1, self.index == 0),
                self._nav_button(f"{self.index + 1}/{self.total_pages}", 0, True),
                self._nav_button(
                    EMOJIS.PAGINATOR.RIGHT or "➡", 1, self.index >= self.total_pages - 1
                ),
                self._close_button(),
            )
            container.add_item(row)

        self.add_item(container)

    def _nav_button(self, label_or_emoji, delta: int, disabled: bool) -> ui.Button:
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
        if delta != 0:

            async def _cb(interaction: discord.Interaction, d=delta):
                self.index = max(0, min(self.total_pages - 1, self.index + d))
                await self.build()
                try:
                    await interaction.response.edit_message(view=self)
                except (discord.InteractionResponded, discord.HTTPException):
                    await interaction.edit_original_response(view=self)

            b.callback = _cb
        else:

            async def _noop(interaction: discord.Interaction):
                await interaction.response.defer()

            b.callback = _noop
        return b

    def _close_button(self) -> ui.Button:
        b = ui.Button(style=ButtonStyle.secondary, emoji=EMOJIS.PAGINATOR.DENY or "⏹")

        async def _cb(interaction: discord.Interaction):
            await interaction.response.defer()
            try:
                if self.message:
                    await self.message.delete()
            except Exception:
                pass
            self.stop()

        b.callback = _cb
        return b


class LeaderboardView(ui.LayoutView):
    PER_PAGE = 5

    def __init__(self, ctx: Context, rows: list):
        super().__init__(timeout=180)
        self.ctx = ctx
        self.bot = ctx.bot
        self.rows = rows
        self.index = 0
        self.message: Optional[discord.Message] = None
        self._resolved: dict[int, dict | None] = {}

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            await interaction.response.send_message(
                await tr("cogs.eco.core.view_not_yours", locale=locale), ephemeral=True
            )
            return False
        return True

    @property
    def total_pages(self) -> int:
        return max(1, (len(self.rows) + self.PER_PAGE - 1) // self.PER_PAGE)

    async def _resolve(self, user_id: int) -> dict | None:
        if user_id in self._resolved:
            return self._resolved[user_id]
        try:
            data = await self.bot.user_cache.get(user_id)
        except Exception:
            data = None
        self._resolved[user_id] = data
        return data

    async def build(self):
        self.clear_items()
        start = self.index * self.PER_PAGE
        page_rows = self.rows[start : start + self.PER_PAGE]
        user_ids = [r["user_id"] for r in self.rows]
        locale = await resolve_locale(
            self.bot,
            user_id=self.ctx.author.id,
            guild_id=self.ctx.guild.id if self.ctx.guild else None,
        )
        if self.ctx.author.id in user_ids:
            user_rank = f"#{user_ids.index(self.ctx.author.id) + 1}"
        else:
            user_rank = await tr("cogs.eco.core.leaderboard_unranked", locale=locale)
        header_sub = await tr(
            "cogs.eco.core.leaderboard_header",
            locale=locale,
            entry_count=len(self.rows),
            page=self.index + 1,
            total_pages=self.total_pages,
            user_rank=user_rank,
        )
        header_title = await tr("cogs.eco.core.leaderboard_title", locale=locale)
        header = ui.TextDisplay(
            f"### {EMOJIS.ECONOMY.MONEY or '💰'} {header_title}\n-# {header_sub}"
        )
        container_items: list = [header, ui.Separator()]

        wallet_e = EMOJIS.ECONOMY.WALLET
        bank_e = EMOJIS.ECONOMY.BANK

        for offset, r in enumerate(page_rows):
            rank = start + offset + 1
            if rank == 1:
                rank_tag = "🥇"
            elif rank == 2:
                rank_tag = "🥈"
            elif rank == 3:
                rank_tag = "🥉"
            else:
                rank_tag = f"`#{rank}`"

            data = await self._resolve(r["user_id"])
            if data:
                username = data.get("name") or "unknown"
                display = data.get("global_name") or username
                name_line = f"{rank_tag} **{username}** | {display} `({r['user_id']})`"
            else:
                name_line = f"{rank_tag} {await tr('cogs.eco.core.leaderboard_unknown_user', locale=locale, user_id=r['user_id'])}"

            level = level_from_xp(r["xp"])
            stats_line = (
                f"-# {wallet_e} **{fmt_short_money(r['wallet'])}** "
                f"· {bank_e} **{fmt_short_money(r['bank'])}** "
                f"· Lv **{level}** "
                f"· Total **{fmt_short_money(r['total'])}**"
            )
            container_items.append(ui.TextDisplay(f"{name_line}\n{stats_line}"))
            container_items.append(ui.Separator())

        if container_items and isinstance(container_items[-1], ui.Separator):
            container_items.pop()

        container = ui.Container(*container_items, accent_colour=COLORS.NEUTRAL)

        if self.total_pages > 1:
            row = ui.ActionRow(
                self._nav_button(EMOJIS.PAGINATOR.LEFT or "⬅", -1, self.index == 0),
                self._nav_button(f"{self.index + 1}/{self.total_pages}", 0, True),
                self._nav_button(
                    EMOJIS.PAGINATOR.RIGHT or "➡", 1, self.index >= self.total_pages - 1
                ),
                self._close_button(),
            )
            container.add_item(row)
        else:
            container.add_item(ui.ActionRow(self._close_button()))

        self.add_item(container)

    @staticmethod
    def _is_emoji(s: str) -> bool:
        if not isinstance(s, str) or not s:
            return False
        if s.startswith("<:") or s.startswith("<a:"):
            return True
        return len(s) <= 4 and not s.isdigit() and not any(c.isalnum() for c in s)

    def _nav_button(self, label_or_emoji, delta: int, disabled: bool) -> ui.Button:
        b = ui.Button(style=ButtonStyle.secondary, disabled=disabled)
        if self._is_emoji(label_or_emoji):
            b.emoji = label_or_emoji
        else:
            b.label = str(label_or_emoji)
        if delta != 0:

            async def _cb(interaction: discord.Interaction, d=delta):
                self.index = max(0, min(self.total_pages - 1, self.index + d))
                await self.build()
                try:
                    await interaction.response.edit_message(view=self)
                except (discord.InteractionResponded, discord.HTTPException):
                    await interaction.edit_original_response(view=self)

            b.callback = _cb
        else:

            async def _noop(interaction: discord.Interaction):
                await interaction.response.defer()

            b.callback = _noop
        return b

    def _close_button(self) -> ui.Button:
        b = ui.Button(style=ButtonStyle.secondary, emoji=EMOJIS.PAGINATOR.DENY or "⏹")

        async def _cb(interaction: discord.Interaction):
            await interaction.response.defer()
            try:
                if self.message:
                    await self.message.delete()
            except Exception:
                pass
            self.stop()

        b.callback = _cb
        return b


class CoreMixin(BaseEcoMixin):
    @command(
        name="open",
        description="Create your economy account to start earning.",
    )
    async def open(self, ctx: Context):
        db = self.bot.db
        exists = await account_exists(db, ctx.author.id)
        if exists:
            return await ctx.warn(await ctx.tr("cogs.eco.core.open_already_exists"))

        acc = await ensure_account(db, ctx.author.id)
        if acc.get("wallet", 0) < 1000:
            diff = 1000 - acc.get("wallet", 0)
            await add_currency(db, ctx.author.id, diff)
            acc["wallet"] = acc.get("wallet", 0) + diff

        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(name=ctx.author.display_name, icon_url=ctx.author.display_avatar.url)
        em.description = await ctx.tr("cogs.eco.core.open_success", prefix=ctx.prefix)
        await ctx.send(embed=em)

    async def _validate_bet(
        self, ctx: Context, bet: int, min_bet: int = 10, max_bet: int = 100000
    ) -> bool:
        if bet < min_bet:
            await ctx.warn(await ctx.tr("cogs.eco.core.bet_min_error", min_bet=min_bet))
            return False
        if bet > max_bet:
            await ctx.warn(await ctx.tr("cogs.eco.core.bet_max_error", max_bet=max_bet))
            return False
        ok = await remove_currency(self.bot.db, ctx.author.id, bet)
        if not ok:
            await ctx.warn(await ctx.tr("cogs.eco.core.insufficient_funds_gamble"))
            return False
        return True

    @command(
        name="balance",
        description="Check your or someone's balance.",
        brief="@wanderer",
        aliases=["bal", "wallet"],
    )
    async def balance(self, ctx: Context, member: Optional[discord.User] = None):
        if member is None and ctx.message.reference and ctx.message.reference.message_id:
            ref = ctx.message.reference.resolved
            if ref is None:
                try:
                    ref = await ctx.channel.fetch_message(ctx.message.reference.message_id)
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    ref = None
            if ref and isinstance(ref.author, discord.Member) and not ref.author.bot:
                member = ref.author
        target = member or ctx.author
        db = self.bot.db

        bal = await get_balance(db, target.id)

        business_rows = await db.fetch(
            "SELECT business_id FROM economy.businesses WHERE user_id = $1", target.id
        )
        business_val = 0
        for r in business_rows:
            if r["business_id"] in BUSINESSES:
                business_val += BUSINESSES[r["business_id"]]["cost"]

        lab = await db.fetchrow("SELECT * FROM economy.labs WHERE user_id = $1", target.id)
        lab_val = 0
        if lab:
            lab_val += lab["ampoules"] * LAB_CONFIG["ampoule_price"]

        comp_val = 0
        user_comp = await get_company_for_user(db, target.id)
        if user_comp:
            comp_val = int(user_comp["vault"])

        inv_rows = await db.fetch(
            "SELECT cost FROM economy.investments WHERE user_id = $1 AND claimed = FALSE", target.id
        )
        invest_val = sum(r["cost"] for r in inv_rows)

        rank = await db.fetchval(
            "SELECT COUNT(*) + 1 FROM economy.users WHERE (wallet + bank) > (SELECT (wallet + bank) FROM economy.users WHERE user_id = $1)",
            target.id,
        )
        total_users = await db.fetchval("SELECT COUNT(*) FROM economy.users")

        xp = bal["xp"]
        level, current_progress, needed = calculate_level_progress(xp)

        percent = current_progress / needed if needed > 0 else 0
        bar = make_progress_bar(percent, length=10)

        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await ctx.tr("cogs.eco.core.balance_title", target_name=target.display_name),
            icon_url=target.display_avatar.url,
        )

        em.add_field(
            name=f"{E.CASH} " + await ctx.tr("cogs.eco.core.balance_field_cash"),
            value=f"```\n{fmt_money(bal['wallet'])}\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.CC} " + await ctx.tr("cogs.eco.core.balance_field_card"),
            value=f"```\n{fmt_money(bal['bank'])} / {fmt_money(bal['bank_max'])}\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.BUSINESS} " + await ctx.tr("cogs.eco.core.balance_field_business"),
            value=f"```\n{fmt_money(business_val)}\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.LAB} " + await ctx.tr("cogs.eco.core.balance_field_laboratory"),
            value=f"```\n{fmt_money(lab_val)}\n```",
            inline=True,
        )
        em.add_field(
            name=f"{E.BANK} " + await ctx.tr("cogs.eco.core.balance_field_company"),
            value=f"```\n{fmt_money(comp_val)}\n```",
            inline=True,
        )
        if invest_val > 0:
            em.add_field(
                name=f"{E.SHARE} " + await ctx.tr("cogs.eco.core.balance_field_investments"),
                value=f"```\n{fmt_money(invest_val)}\n```",
                inline=True,
            )
        em.add_field(
            name=await ctx.tr("cogs.eco.core.balance_field_level", level=level),
            value=f"{bar} **{current_progress:,} / {needed:,} XP**",
            inline=False,
        )

        em.set_footer(
            text=await ctx.tr(
                "cogs.eco.core.balance_footer_rank", rank=rank, total_users=total_users
            )
        )
        await ctx.send(embed=em)

    @command(
        name="deposit", description="Deposit Dallars into your bank.", brief="1000", aliases=["dep"]
    )
    async def deposit(self, ctx: Context, amount: str):
        db = self.bot.db
        bal = await get_balance(db, ctx.author.id)
        if amount.lower() in ("all", "max"):
            amount_int = min(bal["wallet"], bal["bank_max"] - bal["bank"])
        else:
            try:
                amount_int = int(amount.replace(",", ""))
            except ValueError:
                return await ctx.warn(await ctx.tr("cogs.eco.core.invalid_amount"))
        if amount_int <= 0:
            return await ctx.warn(await ctx.tr("cogs.eco.core.amount_must_be_positive"))
        if bal["wallet"] < amount_int:
            return await ctx.warn(await ctx.tr("cogs.eco.core.not_enough_wallet"))
        if bal["bank"] + amount_int > bal["bank_max"]:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.core.bank_capacity_exceeded", bank_max=f"{bal['bank_max']:,}"
                )
            )
        res = await db.execute(
            "UPDATE economy.users SET wallet = wallet - $1, bank = bank + $1 WHERE user_id = $2 AND wallet >= $1",
            amount_int,
            ctx.author.id,
        )
        if res == "UPDATE 0":
            return await ctx.warn(await ctx.tr("cogs.eco.core.not_enough_wallet"))
        await ctx.approve(await ctx.tr("cogs.eco.core.deposit_success", amount=amount_int))

    @command(
        name="withdraw",
        description="Withdraw Dallars from your bank.",
        brief="1000",
        aliases=["with", "wd"],
    )
    async def withdraw(self, ctx: Context, amount: str):
        db = self.bot.db
        bal = await get_balance(db, ctx.author.id)
        if amount.lower() in ("all", "max"):
            amount_int = bal["bank"]
        else:
            try:
                amount_int = int(amount.replace(",", ""))
            except ValueError:
                return await ctx.warn(await ctx.tr("cogs.eco.core.invalid_amount"))
        if amount_int <= 0:
            return await ctx.warn(await ctx.tr("cogs.eco.core.amount_must_be_positive"))
        if bal["bank"] < amount_int:
            return await ctx.warn(await ctx.tr("cogs.eco.core.not_enough_bank"))
        res = await db.execute(
            "UPDATE economy.users SET wallet = wallet + $1, bank = bank - $1 WHERE user_id = $2 AND bank >= $1",
            amount_int,
            ctx.author.id,
        )
        if res == "UPDATE 0":
            return await ctx.warn(await ctx.tr("cogs.eco.core.not_enough_bank"))
        await ctx.approve(await ctx.tr("cogs.eco.core.withdraw_success", amount=amount_int))

    @command(
        name="pay",
        description="Send Dallars to another user.",
        brief="@zecroyn 500",
        aliases=["give", "transfer"],
    )
    async def pay(self, ctx: Context, member: discord.Member, amount: int):
        db = self.bot.db
        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.core.pay_cant_pay_self"))
        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.eco.core.pay_cant_pay_bot"))
        if amount <= 0:
            return await ctx.warn(await ctx.tr("cogs.eco.core.amount_must_be_positive"))
        bal = await get_balance(db, ctx.author.id)
        if bal["wallet"] < amount:
            return await ctx.warn(await ctx.tr("cogs.eco.core.insufficient_funds_gamble"))
        await ensure_account(db, member.id)

        from cogs.economy.modules.lottery.helpers import compute_pay_fee

        fee = compute_pay_fee(amount)
        net = amount - fee

        view = PayConfirmView(
            ctx.author,
            member,
            amount,
            labels={
                "accept": await ctx.tr("cogs.eco.core.button_accept"),
                "decline": await ctx.tr("cogs.eco.core.button_decline"),
            },
        )
        em = Embed(color=COLORS.NEUTRAL)
        prompt_lines = [
            await ctx.tr(
                "cogs.eco.core.pay_confirm_prompt",
                member_mention=member.mention,
                author_mention=ctx.author.mention,
                amount=amount,
            )
        ]
        if fee > 0:
            prompt_lines.append(
                "-# " + await ctx.tr("cogs.eco.core.pay_confirm_fee", fee=fee, net=net)
            )
        em.description = "\n".join(prompt_lines)
        view.message = await ctx.send(content=member.mention, embed=em, view=view)
        await view.wait()

        if view.value is None:
            try:
                await view.message.edit(
                    embed=Embed(
                        color=COLORS.WARN,
                        description=await ctx.tr(
                            "cogs.eco.core.pay_timeout", member_mention=member.mention
                        ),
                    ),
                    view=None,
                )
            except Exception:
                pass
            return
        if view.value is False:
            try:
                await view.message.edit(
                    embed=Embed(
                        color=COLORS.DENY,
                        description=await ctx.tr(
                            "cogs.eco.core.pay_declined",
                            member_mention=member.mention,
                            amount=amount,
                            author_mention=ctx.author.mention,
                        ),
                    ),
                    view=None,
                )
            except Exception:
                pass
            return

        # Take, give and record in one transaction: all of it happens or none does.
        async with db.acquire() as conn, conn.transaction():
            ok = await remove_currency(conn, ctx.author.id, amount)
            if not ok:
                try:
                    await view.message.edit(
                        embed=Embed(
                            color=COLORS.DENY,
                            description=await ctx.tr(
                                "cogs.eco.core.pay_insufficient_final",
                                author_mention=ctx.author.mention,
                            ),
                        ),
                        view=None,
                    )
                except Exception:
                    pass
                return
            await add_currency(conn, member.id, net)
            await conn.execute(
                """
                INSERT INTO economy.transactions (user_id, type, amount, description, counterparty_id, fee)
                VALUES ($1, 'send', $2, $3, $4, $5)
                """,
                ctx.author.id,
                -amount,
                f"Sent to {member.id}",
                member.id,
                fee,
            )
            await conn.execute(
                """
                INSERT INTO economy.transactions (user_id, type, amount, description, counterparty_id, fee)
                VALUES ($1, 'receive', $2, $3, $4, $5)
                """,
                member.id,
                net,
                f"Received from {ctx.author.id}",
                ctx.author.id,
                fee,
            )
        try:
            funnel_rows = await db.fetch(
                (
                    "SELECT counterparty_id, SUM(amount) AS total"
                    " FROM economy.transactions"
                    " WHERE user_id = $1 AND type = 'receive'"
                    " AND created_at > NOW() - INTERVAL '10 minutes'"
                    " AND amount >= 1000000"
                    " GROUP BY counterparty_id"
                ),
                member.id,
            )
            if len(funnel_rows) >= 3:
                senders = sorted(
                    (f"{r['counterparty_id']}:{int(r['total']):,}" for r in funnel_rows)
                )
                drained = await db.fetch(
                    ("SELECT user_id, wallet FROM economy.users WHERE user_id = ANY($1::bigint[])"),
                    [int(r["counterparty_id"]) for r in funnel_rows],
                )
                drained_ids = sorted(
                    str(r["user_id"]) for r in drained if int(r["wallet"] or 0) == 0
                )
                funnel_text = (
                    f"[funnel] {len(funnel_rows)} distinct senders"
                    f" -> {member.id} in 10m"
                    f" ({', '.join(senders)})"
                    f" drained_empty=[{', '.join(drained_ids)}]"
                )
                log.warning(funnel_text)
                try:
                    from bot.slug.compat import CLIENT as _CLIENT

                    error_channel = ctx.bot.get_channel(_CLIENT.ERROR_LOG_CHANNEL_ID)
                    if error_channel is None:
                        error_channel = await ctx.bot.fetch_channel(_CLIENT.ERROR_LOG_CHANNEL_ID)
                    if error_channel is not None:
                        await error_channel.send(
                            embed=Embed(
                                color=COLORS.WARN,
                                description=(
                                    "**Possible funnel**"
                                    f"\nRecipient: {member.mention}"
                                    f" (`{member.id}`)"
                                    f"\nServer: {ctx.guild.name}"
                                    f" (`{ctx.guild.id}`)"
                                    f"\nChannel: {ctx.channel.mention}"
                                    f"\nSenders (10m): {', '.join(senders)}"
                                    "\nDrained empty:"
                                    f" {', '.join(drained_ids) or 'none'}"
                                ),
                            )
                        )
                except Exception:
                    pass
        except Exception:
            pass

        routed_to = None
        if fee > 0 and hasattr(self, "route_pay_fee"):
            try:
                routed_to = await self.route_pay_fee(fee, ctx.author.id, member.id)
            except Exception:
                log.exception("route_pay_fee failed")

        desc = await ctx.tr(
            "cogs.eco.core.pay_success_base",
            author_mention=ctx.author.mention,
            net=net,
            member_mention=member.mention,
        )
        if fee > 0:
            tail = f" Fee: **${fee:,}**"
            if routed_to:
                tail += f" → Lottery #{routed_to}"
            desc += "\n-# " + tail
        try:
            await view.message.edit(
                embed=Embed(color=COLORS.APPROVE, description=desc),
                view=None,
            )
        except Exception:
            pass

    @hybrid_group(
        name="bank",
        description="Manage bank connections with other users.",
        invoke_without_command=True,
    )
    async def bank(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @bank.command(
        name="connect",
        description="Send a bank connection request to a friend.",
        brief="@zecroyn",
    )
    async def bank_connect(
        self,
        ctx: Context,
        member: discord.Member,
    ):
        db = self.bot.db
        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.core.bank_connect_self"))
        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.eco.core.bank_connect_bot"))
        existing = await db.fetchrow(
            "SELECT status FROM economy.bank_connections WHERE (user_id = $1 AND friend_id = $2) OR (user_id = $2 AND friend_id = $1)",
            ctx.author.id,
            member.id,
        )
        if existing:
            if existing["status"] == "accepted":
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.eco.core.bank_connect_already_connected",
                        member_name=member.display_name,
                    )
                )
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.core.bank_connect_already_pending", member_name=member.display_name
                )
            )

        view = BankConnectConfirmView(
            ctx.author,
            member,
            labels={
                "accept": await ctx.tr("cogs.eco.core.button_accept"),
                "decline": await ctx.tr("cogs.eco.core.button_decline"),
            },
        )
        em = Embed(color=COLORS.NEUTRAL)
        em.description = await ctx.tr(
            "cogs.eco.core.bank_connect_prompt",
            member_mention=member.mention,
            author_mention=ctx.author.mention,
        )
        view.message = await ctx.send(content=member.mention, embed=em, view=view)
        await view.wait()

        if view.value is None:
            try:
                await view.message.edit(
                    embed=Embed(
                        color=COLORS.WARN,
                        description=await ctx.tr(
                            "cogs.eco.core.bank_connect_timeout", member_mention=member.mention
                        ),
                    ),
                    view=None,
                )
            except Exception:
                pass
            return
        if view.value is False:
            try:
                await view.message.edit(
                    embed=Embed(
                        color=COLORS.DENY,
                        description=await ctx.tr(
                            "cogs.eco.core.bank_connect_declined",
                            member_mention=member.mention,
                            author_mention=ctx.author.mention,
                        ),
                    ),
                    view=None,
                )
            except Exception:
                pass
            return

        await db.execute(
            "INSERT INTO economy.bank_connections (user_id, friend_id, status) VALUES ($1, $2, 'accepted') ON CONFLICT DO NOTHING",
            ctx.author.id,
            member.id,
        )
        try:
            await view.message.edit(
                embed=Embed(
                    color=COLORS.APPROVE,
                    description=await ctx.tr(
                        "cogs.eco.core.bank_connect_success",
                        author_mention=ctx.author.mention,
                        member_mention=member.mention,
                    ),
                ),
                view=None,
            )
        except Exception:
            pass

    @bank.command(
        name="connections",
        description="View your bank connections.",
        aliases=["friends", "list"],
    )
    async def bank_connections(self, ctx: Context):
        db = self.bot.db
        connections = await db.fetch(
            """
            SELECT user_id, friend_id, created_at FROM economy.bank_connections
            WHERE (user_id = $1 OR friend_id = $1) AND status = 'accepted'
            ORDER BY created_at DESC
            """,
            ctx.author.id,
        )
        if not connections:
            return await ctx.neutral(await ctx.tr("cogs.eco.core.bank_connections_empty"))
        view = BankConnectionsView(ctx, list(connections))
        await view.build()
        view.message = await ctx.send(view=view)

    @bank.command(
        name="upgrade",
        description="Pay to permanently increase your card limit.",
        aliases=["expand"],
        brief="100000",
    )
    async def bank_upgrade(
        self,
        ctx: Context,
        amount: int,
    ):
        if amount <= 0:
            return await ctx.warn(await ctx.tr("cogs.eco.core.amount_must_be_positive"))
        if amount < BANK_UPGRADE_MIN:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.core.bank_upgrade_min_error", min=fmt_money(BANK_UPGRADE_MIN)
                )
            )
        if amount > BANK_UPGRADE_MAX_PER_PURCHASE:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.core.bank_upgrade_max_error",
                    max=fmt_money(BANK_UPGRADE_MAX_PER_PURCHASE),
                )
            )

        db = self.bot.db
        await ensure_account(db, ctx.author.id)
        bal = await get_balance(db, ctx.author.id)

        new_total = int(bal["bank_max"]) + amount
        if new_total > BANK_MAX_CAP:
            allowed = BANK_MAX_CAP - int(bal["bank_max"])
            if allowed <= 0:
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.eco.core.bank_upgrade_already_maxed", cap=fmt_money(BANK_MAX_CAP)
                    )
                )
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.core.bank_upgrade_cap_exceeded",
                    allowed=fmt_money(allowed),
                    cap=fmt_money(BANK_MAX_CAP),
                )
            )

        cost = int(amount * BANK_UPGRADE_RATE)
        if int(bal["wallet"]) < cost:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.core.bank_upgrade_insufficient",
                    cost=fmt_money(cost),
                    amount=fmt_money(amount),
                )
            )

        confirmed = await ctx.prompt(
            title=await ctx.tr("cogs.eco.core.bank_upgrade_title"),
            description=await ctx.tr(
                "cogs.eco.core.bank_upgrade_confirm",
                cost=fmt_money(cost),
                amount=fmt_money(amount),
                new_total=fmt_money(new_total),
            ),
            user=ctx.author,
        )
        if not confirmed:
            return await ctx.neutral(await ctx.tr("cogs.eco.core.bank_upgrade_cancelled"))

        if not await remove_currency(db, ctx.author.id, cost):
            return await ctx.warn(await ctx.tr("cogs.eco.core.bank_upgrade_no_longer_enough"))
        await db.execute(
            "UPDATE economy.users SET bank_max = bank_max + $1 WHERE user_id = $2",
            amount,
            ctx.author.id,
        )
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'bank_upgrade', $2, 'aura', $3)",
                ctx.author.id,
                -cost,
                f"bank upgrade: +{amount}",
            )
        except Exception:
            pass

        await ctx.approve(
            await ctx.tr(
                "cogs.eco.core.bank_upgrade_success",
                emoji=E.CC,
                amount=fmt_money(amount),
                cost=fmt_money(cost),
                new_total=fmt_money(new_total),
            )
        )

    @bank.command(
        name="disconnect",
        description="Disconnect a bank connection.",
        brief="@wanderer",
    )
    async def bank_disconnect(
        self,
        ctx: Context,
        member: discord.Member,
    ):
        db = self.bot.db
        result = await db.execute(
            "DELETE FROM economy.bank_connections WHERE (user_id = $1 AND friend_id = $2) OR (user_id = $2 AND friend_id = $1)",
            ctx.author.id,
            member.id,
        )
        if result.endswith(" 0"):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.core.bank_disconnect_no_connection", member_name=member.display_name
                )
            )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.core.bank_disconnect_success",
                emoji=E.BANK or "🏦",
                member_mention=member.mention,
            )
        )

    @command(
        name="transactions",
        description="View recent transactions.",
        brief="@wanderer",
        aliases=["txns"],
    )
    async def transactions(self, ctx: Context, member: Optional[discord.Member] = None):
        target = member or ctx.author
        db = self.bot.db
        rows = await db.fetch(
            "SELECT type, amount, description, created_at FROM economy.transactions WHERE user_id = $1 ORDER BY created_at DESC LIMIT 500",
            target.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.eco.core.transactions_empty"))

        lines = []
        for r in rows:
            sign = "+" if r["amount"] > 0 else ""
            ts = int(r["created_at"].timestamp())
            desc = r["description"] or r["type"]
            desc = re.sub(r"(?<![<@\d])(\d{17,20})(?!\d)", r"<@\1>", desc)
            lines.append(f"`{sign}${r['amount']:,}` — {desc} • <t:{ts}:R>")

        per_page = 10
        embeds = []
        for i in range(0, len(lines), per_page):
            em = Embed(color=COLORS.NEUTRAL, description="\n".join(lines[i : i + per_page]))
            em.set_author(
                name=await ctx.tr(
                    "cogs.eco.core.transactions_title", target_name=target.display_name
                ),
                icon_url=target.display_avatar.url,
            )
            embeds.append(em)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=True)
        await paginator.start()

    @command(
        name="leaderboard",
        description="View the richest users.",
        brief="leaderboard",
        aliases=["lb", "top", "rich"],
    )
    async def leaderboard(self, ctx: Context):
        db = self.bot.db
        rows = await db.fetch(
            """
            SELECT user_id, wallet, bank, xp, (wallet + bank) AS total
            FROM economy.users
            ORDER BY total DESC
            LIMIT 100
            """
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.eco.core.leaderboard_empty"))

        view = LeaderboardView(ctx, list(rows))
        await view.build()
        view.message = await ctx.send(view=view)

    @command(
        name="networth",
        description="View total net worth including shares.",
        brief="@wanderer",
        aliases=["net", "nw"],
    )
    async def networth(self, ctx: Context, member: Optional[discord.Member] = None):
        target = member or ctx.author
        db = self.bot.db
        bal = await get_balance(db, target.id)
        shares = await db.fetch(
            "SELECT * FROM economy.user_shares WHERE user_id = $1",
            target.id,
        )
        share_value = sum(int(s["shares"] * s["avg_price"]) for s in shares)
        total_aura = bal["wallet"] + bal["bank"] + share_value
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await ctx.tr("cogs.eco.core.networth_title", target_name=target.display_name),
            icon_url=target.display_avatar.url,
        )
        em.description = await ctx.tr(
            "cogs.eco.core.networth_desc",
            wallet=bal["wallet"],
            bank=bal["bank"],
            shares=share_value,
            total=total_aura,
        )
        em.set_footer(
            text=await ctx.tr("cogs.eco.core.networth_footer_level", level=bal["level"]),
            icon_url="https://images-ext-1.discordapp.net/external/qXZokJuSEG20fmRSUVmvAge3UKs_9eHvn1-0JZVlamg/https/cdn.discordapp.com/emojis/1474714164248444940.webp?format=webp&width=256&height=256",
        )
        await ctx.send(embed=em)
