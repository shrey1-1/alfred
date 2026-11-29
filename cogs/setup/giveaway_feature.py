# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
import traceback
from bot.slug.compat import COLORS
import discord
import asyncio
import json
import random
from typing import Optional, Dict, List, Any
from datetime import datetime, timezone
from bot.slug.compat import EMOJIS
from bot.slug.compat import invite_total
from bot.slug.compat import Paginator
from bot.slug.compat import Context
from bot.slug.compat import tr, resolve_locale
from bot.slug.compat import log


class ParticipantNavigationModal(discord.ui.Modal, title="Page Navigation"):
    def __init__(self, paginator):
        super().__init__()
        self.paginator = paginator
        self.page_input = discord.ui.TextInput(
            label=f"Enter page number (1-{len(paginator.pages)})",
            placeholder="e.g., 5",
            min_length=1,
            max_length=len(str(len(paginator.pages))),
            style=discord.TextStyle.short,
            required=True,
        )
        self.add_item(self.page_input)

    async def on_submit(self, interaction: discord.Interaction):
        locale = (
            await resolve_locale(
                self.paginator.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            if self.paginator.bot
            else "en"
        )
        try:
            page_num = int(self.page_input.value)
            if 1 <= page_num <= len(self.paginator.pages):
                self.paginator.current_page = page_num - 1
                self.paginator.update_buttons()
                await self.paginator.update_page(interaction)
                await interaction.followup.send(
                    await tr(
                        "cogs.giveaway.navigation_modal.success", locale=locale, page_num=page_num
                    ),
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    await tr(
                        "cogs.giveaway.navigation_modal.invalid_range",
                        locale=locale,
                        max=len(self.paginator.pages),
                    ),
                    ephemeral=True,
                )
        except ValueError:
            await interaction.response.send_message(
                await tr("cogs.giveaway.navigation_modal.invalid_input", locale=locale),
                ephemeral=True,
            )


class ParticipantPaginator(discord.ui.View):
    def __init__(self, pages, author_id: int, bot=None, guild_id: Optional[int] = None):
        super().__init__(timeout=180)
        self.pages = pages
        self.current_page = 0
        self.author_id = author_id
        self.bot = bot
        self.guild_id = guild_id

        self.prev_btn = discord.ui.Button(
            emoji=EMOJIS.PAGINATOR.LEFT or "⬅",
            style=discord.ButtonStyle.secondary,
        )
        self.nav_btn = discord.ui.Button(
            emoji=EMOJIS.PAGINATOR.FILTER or "\U0001f522",
            style=discord.ButtonStyle.secondary,
        )
        self.next_btn = discord.ui.Button(
            emoji=EMOJIS.PAGINATOR.RIGHT or "➡",
            style=discord.ButtonStyle.secondary,
        )
        self.cancel_btn = discord.ui.Button(
            emoji=EMOJIS.PAGINATOR.DENY or "⏹",
            style=discord.ButtonStyle.secondary,
        )
        self.prev_btn.callback = self._prev
        self.nav_btn.callback = self._nav
        self.next_btn.callback = self._next
        self.cancel_btn.callback = self._cancel
        for b in (self.prev_btn, self.nav_btn, self.next_btn, self.cancel_btn):
            self.add_item(b)
        self.update_buttons()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            locale = (
                await resolve_locale(
                    self.bot,
                    user_id=interaction.user.id,
                    guild_id=interaction.guild.id if interaction.guild else None,
                )
                if self.bot
                else "en"
            )
            await interaction.response.send_message(
                await tr("cogs.giveaway.paginator.not_authorized", locale=locale), ephemeral=True
            )
            return False
        return True

    def update_buttons(self):
        self.prev_btn.disabled = self.current_page == 0
        self.next_btn.disabled = self.current_page == len(self.pages) - 1

    async def _prev(self, interaction: discord.Interaction):
        self.current_page = max(0, self.current_page - 1)
        self.update_buttons()
        await self.update_page(interaction)

    async def _nav(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ParticipantNavigationModal(self))

    async def _next(self, interaction: discord.Interaction):
        self.current_page = min(len(self.pages) - 1, self.current_page + 1)
        self.update_buttons()
        await self.update_page(interaction)

    async def _cancel(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await interaction.delete_original_response()
        self.stop()

    async def update_page(self, interaction: discord.Interaction):
        locale = (
            await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            if self.bot
            else "en"
        )
        embed = discord.Embed(
            title=await tr("cogs.giveaway.participants_embed.title", locale=locale),
            description="\n".join(self.pages[self.current_page]),
            color=discord.Color.blurple(),
        )
        embed.set_footer(
            text=await tr(
                "cogs.giveaway.participants_embed.footer",
                locale=locale,
                current=self.current_page + 1,
                total=len(self.pages),
                count=sum(len(p) for p in self.pages),
            )
        )
        try:
            if interaction.response.is_done():
                await interaction.edit_original_response(embed=embed, view=self)
            else:
                await interaction.response.edit_message(embed=embed, view=self)
        except discord.HTTPException as exc:
            if exc.code == 40060:
                try:
                    await interaction.edit_original_response(embed=embed, view=self)
                except discord.HTTPException:
                    pass
            else:
                raise


class GiveawayView(discord.ui.View):
    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot

    async def safe_edit(self, message, embed):
        await asyncio.sleep(2)
        try:
            await message.edit(embed=embed)
        except Exception:
            pass

    @discord.ui.button(emoji="🎉", style=discord.ButtonStyle.primary, custom_id="giveaway_join")
    async def join_giveaway(self, interaction: discord.Interaction, button: discord.ui.Button):
        message_id = interaction.message.id
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )

        gw_key = f"giveaway:{message_id}:data"
        gw_data = await self.bot.redis.get(gw_key)

        if gw_data:
            gw = json.loads(gw_data)
        else:
            gw_row = await self.bot.db.fetchrow(
                "SELECT * FROM public.giveaways WHERE message_id = $1", message_id
            )
            if gw_row:
                gw = dict(gw_row)
                if isinstance(gw.get("ends_at"), datetime):
                    gw["ends_at"] = gw["ends_at"].isoformat()
                if isinstance(gw.get("starts_at"), datetime):
                    gw["starts_at"] = gw["starts_at"].isoformat()
                await self.bot.redis.set(gw_key, json.dumps(gw), ex=60)
            else:
                gw = None

        if not gw:
            return await interaction.response.send_message(
                await tr("cogs.giveaway.join.not_found", locale=locale), ephemeral=True
            )

        if gw["ended"]:
            return await interaction.response.send_message(
                await tr("cogs.giveaway.join.ended", locale=locale), ephemeral=True
            )

        if (
            gw["req_role_id"]
            and interaction.guild.get_role(gw["req_role_id"]) not in interaction.user.roles
        ):
            return await interaction.response.send_message(
                await tr(
                    "cogs.giveaway.join.missing_required_role",
                    locale=locale,
                    role=f"<@&{gw['req_role_id']}>",
                ),
                ephemeral=True,
            )

        if (
            gw["req_ignore_role_id"]
            and interaction.guild.get_role(gw["req_ignore_role_id"]) in interaction.user.roles
        ):
            return await interaction.response.send_message(
                await tr(
                    "cogs.giveaway.join.has_blocked_role",
                    locale=locale,
                    role=f"<@&{gw['req_ignore_role_id']}>",
                ),
                ephemeral=True,
            )

        if gw["req_level"]:
            level_key = f"member_level:{interaction.guild.id}:{interaction.user.id}"
            level = await self.bot.redis.get(level_key)
            if level is None:
                level_data = await self.bot.db.fetchval(
                    "SELECT level FROM level.member WHERE guild_id = $1 AND user_id = $2",
                    interaction.guild.id,
                    interaction.user.id,
                )
                level = level_data or 0
                await self.bot.redis.set(level_key, level, ex=300)
            else:
                level = int(level)
            if level < gw["req_level"]:
                return await interaction.response.send_message(
                    await tr(
                        "cogs.giveaway.join.insufficient_level",
                        locale=locale,
                        level=gw["req_level"],
                    ),
                    ephemeral=True,
                )

        if gw["req_messages"]:
            msg_key = f"member_messages:{interaction.guild.id}:{interaction.user.id}"
            messages = await self.bot.redis.get(msg_key)
            if messages is None:
                msg_data = await self.bot.db.fetchval(
                    "SELECT SUM(messages_sent) FROM statistics.member_activity WHERE guild_id = $1 AND user_id = $2",
                    interaction.guild.id,
                    interaction.user.id,
                )
                messages = int(msg_data or 0)
                await self.bot.redis.set(msg_key, messages, ex=300)
            else:
                messages = int(messages)
            if messages < gw["req_messages"]:
                return await interaction.response.send_message(
                    await tr(
                        "cogs.giveaway.join.insufficient_messages",
                        locale=locale,
                        amount=gw["req_messages"],
                    ),
                    ephemeral=True,
                )

        if gw.get("req_invites"):
            inv_key = f"member_invites:{interaction.guild.id}:{interaction.user.id}"
            invites = await self.bot.redis.get(inv_key)
            if invites is None:
                inv_data = await self.bot.db.fetchrow(
                    "SELECT regular, bonus, rejoins, leaves FROM public.invite_data WHERE guild_id = $1 AND user_id = $2",
                    interaction.guild.id,
                    interaction.user.id,
                )
                invites = invite_total(inv_data)
                await self.bot.redis.set(inv_key, invites, ex=300)
            else:
                invites = int(invites)

            if invites < gw["req_invites"]:
                return await interaction.response.send_message(
                    await tr(
                        "cogs.giveaway.join.insufficient_invites",
                        locale=locale,
                        amount=gw["req_invites"],
                    ),
                    ephemeral=True,
                )

        try:
            await self.bot.db.execute(
                "INSERT INTO public.giveaway_entrants (message_id, user_id) VALUES ($1, $2)",
                message_id,
                interaction.user.id,
            )
            msg = await tr("cogs.giveaway.join.success", locale=locale)
            try:
                await interaction.response.send_message(msg, ephemeral=True)
            except discord.HTTPException:
                await interaction.followup.send(msg, ephemeral=True)

            count_key = f"giveaway:{message_id}:entries"
            count = await self.bot.redis.incr(count_key)
            if int(count) <= 1:
                db_count = await self.bot.db.fetchval(
                    "SELECT COUNT(*) FROM public.giveaway_entrants WHERE message_id = $1",
                    message_id,
                )
                if db_count > int(count):
                    await self.bot.redis.set(count_key, db_count)
                    count = db_count

            embed = interaction.message.embeds[0]
            embed.set_field_at(0, name="Entries", value=str(count))
            lock_key = f"giveaway:{message_id}:edit_lock"
            if await self.bot.redis.set(lock_key, "1", nx=True, ex=4):
                asyncio.create_task(self.safe_edit(interaction.message, embed))

        except Exception:
            await self.bot.db.execute(
                "DELETE FROM public.giveaway_entrants WHERE message_id = $1 AND user_id = $2",
                message_id,
                interaction.user.id,
            )
            msg = await tr("cogs.giveaway.join.left", locale=locale)
            try:
                await interaction.response.send_message(msg, ephemeral=True)
            except discord.HTTPException:
                await interaction.followup.send(msg, ephemeral=True)

            count_key = f"giveaway:{message_id}:entries"
            count = await self.bot.redis.decr(count_key)
            if int(count) < 0:
                await self.bot.redis.set(count_key, 0)
                count = 0

            embed = interaction.message.embeds[0]
            embed.set_field_at(0, name="Entries", value=str(count))
            lock_key = f"giveaway:{message_id}:edit_lock"
            if await self.bot.redis.set(lock_key, "1", nx=True, ex=4):
                asyncio.create_task(self.safe_edit(interaction.message, embed))

    @discord.ui.button(
        label="Participants", style=discord.ButtonStyle.secondary, custom_id="giveaway_participants"
    )
    async def view_participants(self, interaction: discord.Interaction, button: discord.ui.Button):
        message_id = interaction.message.id
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        entrants = await self.bot.db.fetch(
            "SELECT user_id FROM public.giveaway_entrants WHERE message_id = $1", message_id
        )
        if not entrants:
            return await interaction.response.send_message(
                await tr("cogs.giveaway.participants.empty", locale=locale), ephemeral=True
            )

        users = [f"<@{r['user_id']}>" for r in entrants]
        pages = [users[i : i + 10] for i in range(0, len(users), 10)]
        total = len(users)

        paginator = ParticipantPaginator(
            pages,
            interaction.user.id,
            bot=self.bot,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        first = discord.Embed(
            title=await tr("cogs.giveaway.participants_embed.title", locale=locale),
            description="\n".join(pages[0]),
            color=COLORS.NEUTRAL,
        )
        first.set_footer(
            text=await tr(
                "cogs.giveaway.participants_embed.footer",
                locale=locale,
                current=1,
                total=len(pages),
                count=total,
            )
        )
        try:
            await interaction.response.send_message(embed=first, view=paginator, ephemeral=True)
        except discord.HTTPException:
            await interaction.followup.send(embed=first, view=paginator, ephemeral=True)


GIVEAWAY_EMOJI = "🎉"


async def _member_meets_requirements(bot, gw, member: discord.Member) -> bool:
    guild = member.guild

    req_role = gw.get("req_role_id")
    if req_role:
        member_role_ids = {r.id for r in member.roles}
        if req_role not in member_role_ids:
            return False

    req_ignore = gw.get("req_ignore_role_id")
    if req_ignore:
        member_role_ids = {r.id for r in member.roles}
        if req_ignore in member_role_ids:
            return False

    req_lvl = gw.get("req_level")
    if req_lvl:
        level = (
            await bot.db.fetchval(
                "SELECT level FROM level.member WHERE guild_id = $1 AND user_id = $2",
                guild.id,
                member.id,
            )
            or 0
        )
        if int(level) < req_lvl:
            return False

    req_msgs = gw.get("req_messages")
    if req_msgs:
        messages = await bot.db.fetchval(
            "SELECT SUM(messages_sent) FROM statistics.member_activity WHERE guild_id = $1 AND user_id = $2",
            guild.id,
            member.id,
        )
        if int(messages or 0) < req_msgs:
            return False

    req_invs = gw.get("req_invites")
    if req_invs:
        inv = await bot.db.fetchrow(
            "SELECT regular, bonus, rejoins, leaves FROM public.invite_data WHERE guild_id = $1 AND user_id = $2",
            guild.id,
            member.id,
        )
        invites = invite_total(inv)
        if invites < req_invs:
            return False

    return True


async def _collect_entrant_ids(bot, gw, msg) -> List[int]:
    guild = bot.get_guild(gw["guild_id"])
    if not guild:
        try:
            guild = await bot.fetch_guild(gw["guild_id"])
        except Exception:
            pass

    if not guild:
        return []

    entrant_set = set()

    rows = await bot.db.fetch(
        "SELECT user_id FROM public.giveaway_entrants WHERE message_id = $1", msg.id
    )
    for r in rows:
        entrant_set.add(r["user_id"])

    if msg and getattr(msg, "reactions", None):
        gw_emoji = str(gw.get("emoji")) if gw.get("emoji") else GIVEAWAY_EMOJI
        for rx in msg.reactions:
            rx_str = str(rx.emoji)
            if (
                rx_str == gw_emoji
                or rx_str == GIVEAWAY_EMOJI
                or (hasattr(rx.emoji, "name") and rx.emoji.name == "tada")
            ):
                try:
                    async for user in rx.users(limit=2000):
                        if not user.bot:
                            entrant_set.add(user.id)
                except Exception:
                    pass

    valid_user_ids: List[int] = []
    members: Dict[int, discord.Member] = {}
    missing: List[int] = []
    for user_id in entrant_set:
        member = guild.get_member(user_id)
        if member is not None:
            members[user_id] = member
        else:
            missing.append(user_id)

    if missing:
        if guild.chunked:
            chunked = list(guild.members)
        else:
            try:
                chunked = await guild.chunk(cache=False)
            except Exception:
                chunked = list(guild.members)
        by_id = {member.id: member for member in chunked}
        still_missing: List[int] = []
        for user_id in missing:
            member = by_id.get(user_id)
            if member is not None:
                members[user_id] = member
            else:
                still_missing.append(user_id)
        missing = still_missing

    for user_id in missing:
        try:
            members[user_id] = await guild.fetch_member(user_id)
        except discord.NotFound:
            continue
        except discord.HTTPException as exc:
            if getattr(exc, "status", None) == 429:
                await asyncio.sleep(min(float(getattr(exc, "retry_after", 1.0) or 1.0), 5.0))
                try:
                    members[user_id] = await guild.fetch_member(user_id)
                except Exception:
                    continue
            continue
        except Exception:
            continue

    for user_id, member in members.items():
        if member and not member.bot:
            if await _member_meets_requirements(bot, gw, member):
                valid_user_ids.append(user_id)
                await bot.db.execute(
                    "INSERT INTO public.giveaway_entrants (message_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                    msg.id,
                    user_id,
                )

    return valid_user_ids


async def _build_eligible(bot, gw, msg) -> List[int]:
    """Weighted eligible pool (bonus roles multiply/add a member's entries)."""
    guild = bot.get_guild(gw["guild_id"])
    if not guild:
        try:
            guild = await bot.fetch_guild(gw["guild_id"])
        except Exception:
            pass

    if not guild:
        return []

    bonus_role_ids = gw.get("bonus_role_ids") or []
    multipliers = gw.get("bonus_role_multipliers") or []
    stack_bonus = gw.get("stack_bonus", True)

    if not bonus_role_ids and gw.get("req_bonus_role_id"):
        bonus_role_ids = [gw["req_bonus_role_id"]]
        multipliers = [2]

    bonus_map = {}
    for i, r_id in enumerate(bonus_role_ids):
        mult = multipliers[i] if i < len(multipliers) else 2
        bonus_map[r_id] = mult

    eligible: List[int] = []
    for user_id in await _collect_entrant_ids(bot, gw, msg):
        member = guild.get_member(user_id)
        weight = 1
        if member and bonus_map:
            matching_multipliers = []
            for r_id, mult in bonus_map.items():
                role = guild.get_role(r_id)
                if role and role in member.roles:
                    matching_multipliers.append(mult)

            if matching_multipliers:
                if stack_bonus:
                    weight = 1 + sum(m - 1 for m in matching_multipliers)
                else:
                    weight = max(matching_multipliers)

        eligible.extend([user_id] * weight)
    return eligible


async def reroll_giveaway(bot, message_id: int, channel_id: int, winners_count: int = 1):
    gw = await bot.db.fetchrow("SELECT * FROM public.giveaways WHERE message_id = $1", message_id)
    if not gw:
        return None

    channel = bot.get_channel(channel_id)
    guild_locale = await resolve_locale(bot, guild_id=gw["guild_id"])
    msg = None
    if channel:
        try:
            msg = await channel.fetch_message(message_id)
        except discord.NotFound:
            pass
    if msg is None:
        return []

    eligible = await _build_eligible(bot, gw, msg)
    if not eligible:
        channel_locale = guild_locale
        win_view = discord.ui.View()
        win_view.add_item(discord.ui.Button(label="Jump to Message", url=msg.jump_url))
        await channel.send(
            await tr(
                "cogs.giveaway.reroll.no_valid_winner", locale=channel_locale, prize=gw["prize"]
            ),
            view=win_view,
        )
        return []

    winners = []
    unique_eligible = list(set(eligible))
    actual_winners = min((winners_count if winners_count else gw["winners"]), len(unique_eligible))

    for _ in range(actual_winners):
        if not eligible:
            break
        w = random.choice(eligible)
        winners.append(w)
        eligible = [x for x in eligible if x != w]

    if channel:
        try:
            win_view = discord.ui.View()
            win_view.add_item(discord.ui.Button(label="Jump to Message", url=msg.jump_url))
            if winners:
                await channel.send(
                    await tr(
                        "cogs.giveaway.reroll.winners_announcement",
                        locale=guild_locale,
                        winners=_mention_names(winners),
                        prize=gw["prize"],
                    ),
                    view=win_view,
                )
            else:
                await channel.send(
                    await tr(
                        "cogs.giveaway.reroll.no_valid_winner",
                        locale=guild_locale,
                        prize=gw["prize"],
                    ),
                    view=win_view,
                )
        except discord.NotFound:
            pass

    if winners and msg and gw.get("dm_winners"):
        guild = bot.get_guild(gw["guild_id"])
        guild_name = guild.name if guild else "the server"
        icon_url = guild.icon.url if guild and guild.icon else bot.user.display_avatar.url

        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Jump to Message", url=msg.jump_url))

        for w in winners:
            user = bot.get_user(w)
            if not user:
                try:
                    user = await bot.fetch_user(w)
                except discord.NotFound:
                    pass
            if user:
                user_locale = await resolve_locale(bot, user_id=w, guild_id=gw["guild_id"])
                embed = discord.Embed(
                    description=await tr(
                        "cogs.giveaway.reroll.dm_description", locale=user_locale, prize=gw["prize"]
                    ),
                    color=COLORS.NEUTRAL,
                )
                embed.set_author(
                    name=await tr(
                        "cogs.giveaway.reroll.dm_author",
                        locale=user_locale,
                        prize=gw["prize"],
                        guild=guild_name,
                    ),
                    icon_url=icon_url,
                    url=msg.jump_url,
                )
                try:
                    await user.send(embed=embed, view=view)
                except discord.HTTPException:
                    pass

    return winners


async def _display_name(bot, user_id: int) -> str:
    user = bot.get_user(user_id)
    if user is None:
        try:
            user = await bot.fetch_user(user_id)
        except Exception:
            user = None
    if user is None:
        return f"User {user_id}"
    return getattr(user, "display_name", None) or user.name


async def _bold_names(bot, user_ids: List[int]) -> str:
    names = [await _display_name(bot, uid) for uid in user_ids]
    return ", ".join(f"**{name}**" for name in names)


def _mention_names(user_ids: List[int]) -> str:
    return ", ".join(f"<@{uid}>" for uid in user_ids)


async def _release_end_claim(
    bot,
    message_id: int,
) -> None:
    """Return a claimed giveaway to the queue so the loop retries it."""
    try:
        await bot.db.execute(
            "UPDATE public.giveaways SET ended = FALSE WHERE message_id = $1",
            message_id,
        )
    except Exception:
        traceback.print_exc()


async def end_giveaway(bot, message_id: int):
    gw = await bot.db.fetchrow(
        "UPDATE public.giveaways SET ended = TRUE WHERE message_id = $1 AND ended = FALSE RETURNING *",
        message_id,
    )
    if not gw:
        return

    await bot.redis.delete(f"giveaway:{message_id}:data")

    channel = bot.get_channel(gw["channel_id"])
    if not channel:
        try:
            channel = await bot.fetch_channel(gw["channel_id"])
        except (discord.NotFound, discord.Forbidden) as e:
            log.warning(
                "giveaway %s: channel %s is unavailable (%s); marking it ended",
                message_id,
                gw["channel_id"],
                e,
            )
            return
        except Exception as e:
            log.warning(
                "giveaway %s: could not fetch channel %s: %s",
                message_id,
                gw["channel_id"],
                e,
            )
    if not channel:
        await _release_end_claim(bot, message_id)
        return

    try:
        msg = await channel.fetch_message(message_id)
    except discord.NotFound:
        return
    except Exception as e:
        log.warning("giveaway %s: could not fetch message: %s", message_id, e)
        await _release_end_claim(bot, message_id)
        return

    eligible = await _build_eligible(bot, gw, msg)

    winners = []
    if eligible:
        unique_eligible = list(set(eligible))
        actual_winners = min(gw["winners"], len(unique_eligible))
        for _ in range(actual_winners):
            if not eligible:
                break
            w = random.choice(eligible)
            winners.append(w)
            eligible = [x for x in eligible if x != w]

    ends_at = gw["ends_at"]
    if hasattr(ends_at, "timestamp"):
        ts = int(ends_at.timestamp())
    else:
        ts = 0

    end_time_str = f"Ended at: <t:{ts}:f> (<t:{ts}:R>)"

    if msg.embeds:
        embed = msg.embeds[0].copy()
    else:
        embed = discord.Embed(title=f"Giveaway: {gw['prize']}")
    embed.color = COLORS.NEUTRAL

    if gw.get("use_reaction"):
        end_view = None
    else:
        end_view = GiveawayView(bot)
        for child in end_view.children:
            if getattr(child, "custom_id", None) == "giveaway_join":
                child.disabled = True

    win_view = discord.ui.View()
    win_view.add_item(discord.ui.Button(label="Jump to Message", url=msg.jump_url))

    guild_locale = await resolve_locale(bot, guild_id=gw["guild_id"])
    host_text = f"**{await _display_name(bot, gw['host_id'])}**"
    try:
        if winners:
            win_text = await _bold_names(bot, winners)
            embed.description = f"> {end_time_str}\n> Hosted by: {host_text}\n> Winners: {win_text}"
            announcement = await tr(
                "cogs.giveaway.end.winners_announcement",
                locale=guild_locale,
                winners=_mention_names(winners),
                host=_mention_names([gw["host_id"]]),
                prize=gw["prize"],
            )
        else:
            embed.description = (
                f"> {end_time_str}\n> Hosted by: {host_text}\n> Winners: None (Not enough entrants)"
            )
            announcement = await tr(
                "cogs.giveaway.end.no_entrants", locale=guild_locale, prize=gw["prize"]
            )
        await msg.edit(content="🎉 **GIVEAWAY ENDED** 🎉", embed=embed, view=end_view)
    except Exception:
        traceback.print_exc()
        await _release_end_claim(bot, message_id)
        return

    try:
        await channel.send(announcement, view=win_view)
    except Exception:
        traceback.print_exc()

    if winners and gw.get("dm_winners"):
        guild = bot.get_guild(gw["guild_id"])
        guild_name = guild.name if guild else "the server"
        icon_url = guild.icon.url if guild and guild.icon else bot.user.display_avatar.url

        dm_view = discord.ui.View()
        dm_view.add_item(discord.ui.Button(label="Jump to Message", url=msg.jump_url))

        for w in winners:
            user = bot.get_user(w)
            if not user:
                try:
                    user = await bot.fetch_user(w)
                except discord.NotFound:
                    continue
            if user:
                user_locale = await resolve_locale(bot, user_id=w, guild_id=gw["guild_id"])
                dm_embed = discord.Embed(color=COLORS.NEUTRAL)
                dm_embed.set_author(
                    name=await tr(
                        "cogs.giveaway.end.dm_author",
                        locale=user_locale,
                        prize=gw["prize"],
                        guild=guild_name,
                    ),
                    icon_url=icon_url,
                    url=msg.jump_url,
                )
                try:
                    await user.send(embed=dm_embed, view=dm_view)
                except discord.HTTPException:
                    pass


async def start_giveaway_loop(bot):
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            now = datetime.now(timezone.utc)
            ended_giveaways = await bot.db.fetch(
                "SELECT message_id FROM public.giveaways WHERE ended = FALSE AND ends_at <= $1 AND started = TRUE AND COALESCE(is_template, FALSE) = FALSE",
                now,
            )
            for gw in ended_giveaways:
                await end_giveaway(bot, gw["message_id"])

            scheduled_giveaways = await bot.db.fetch(
                "SELECT * FROM public.giveaways WHERE started = FALSE AND starts_at <= $1 AND ended = FALSE AND COALESCE(is_template, FALSE) = FALSE",
                now,
            )
            for gw in scheduled_giveaways:
                duration = gw["ends_at"] - gw["starts_at"]
                new_ends_at = datetime.now(timezone.utc) + duration

                await bot.db.execute(
                    "UPDATE public.giveaways SET started = TRUE, ends_at = $1 WHERE message_id = $2",
                    new_ends_at,
                    gw["message_id"],
                )

                channel = bot.get_channel(gw["channel_id"])
                if channel:
                    try:
                        msg = await channel.fetch_message(gw["message_id"])
                        embed = msg.embeds[0]

                        if embed.description:
                            lines = embed.description.split("\n")
                            new_lines = []
                            for line in lines:
                                if line.startswith("> Starts:"):
                                    continue
                                if line.startswith("> Ends:"):
                                    new_lines.append(
                                        f"> Ends: <t:{int(new_ends_at.timestamp())}:f> (<t:{int(new_ends_at.timestamp())}:R>)"
                                    )
                                else:
                                    new_lines.append(line)
                            embed.description = "\n".join(new_lines)

                        if gw.get("use_reaction"):
                            await msg.edit(
                                content="🎉 **GIVEAWAY START** 🎉", embed=embed, view=None
                            )
                            try:
                                await msg.add_reaction(GIVEAWAY_EMOJI)
                            except discord.HTTPException:
                                pass
                        else:
                            view = GiveawayView(bot)
                            await msg.edit(
                                content="🎉 **GIVEAWAY START** 🎉", embed=embed, view=view
                            )
                    except discord.NotFound:
                        pass
        except Exception as e:
            traceback.print_exc()

        await asyncio.sleep(15)


__all__ = [
    "ParticipantNavigationModal",
    "ParticipantPaginator",
    "GiveawayView",
    "reroll_giveaway",
    "end_giveaway",
    "start_giveaway_loop",
]
