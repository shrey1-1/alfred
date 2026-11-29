# Copied from slug (https://github.com/slug-discord/slug), MIT License, Copyright (c) 2026 slug.
import random
import re
import types
import discord
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from discord.ui import Modal, TextInput
from discord.ext.commands import Context
from typing import Dict, Any, Optional, Union

_TRANSFORM_RE = re.compile(r"\{(lower|upper|title|capitalize|len|strip|replace)\(([^){}]*)\)\}")

_RANDOM_CHOICE_RE = re.compile(r"\{choice:([a-zA-Z0-9_.\-]+):([^{}]*)\}")
_RANDOM_RANGE_NAMED_RE = re.compile(r"\{range:([a-zA-Z0-9_.\-]+):(\d+)-(\d+)\}")
_RANDOM_CHOOSE_RE = re.compile(r"\{(?:choose|random):([^{}]*)\}")
_RANDOM_RANGE_RE = re.compile(r"\{range:(\d+)-(\d+)\}")

_IST = ZoneInfo("Asia/Kolkata")
_UTC = timezone.utc

EMBED_KEYS = {
    "title",
    "description",
    "color",
    "thumbnail",
    "image",
    "footer",
    "author",
    "timestamp",
    "field",
    "url",
}


class ActionExecutor:
    @staticmethod
    def _build_embed_from_flat_data(
        data: Dict[str, Any], interaction: discord.Interaction = None
    ) -> Optional[discord.Embed]:
        present = EMBED_KEYS & set(data.keys())
        if not present:
            return None

        embed = discord.Embed()

        if "title" in data:
            embed.title = str(data["title"])
        if "description" in data:
            val = str(data["description"])
            if interaction:
                val = ActionExecutor._replace_placeholders(val, interaction)
            embed.description = val
        if "url" in data and data["url"] != data.get("_action_url"):
            url_val = str(data["url"]).strip()
            if url_val and url_val.startswith("http"):
                embed.url = url_val
        if "color" in data:
            try:
                c_val = data["color"]
                if isinstance(c_val, int):
                    embed.color = discord.Color(c_val)
                else:
                    c = str(c_val).replace("#", "")
                    embed.color = discord.Color(int(c, 16))
            except (ValueError, TypeError):
                pass
        if "thumbnail" in data:
            thumb_val = str(data["thumbnail"]).strip()
            if thumb_val and thumb_val.startswith("http"):
                embed.set_thumbnail(url=thumb_val)
        if "image" in data:
            img_val = str(data["image"]).strip()
            if img_val and img_val.startswith("http"):
                embed.set_image(url=img_val)
        if "timestamp" in data:
            if str(data["timestamp"]).lower() == "true":
                embed.timestamp = discord.utils.utcnow()
        if "footer" in data:
            footer_val = str(data["footer"])
            parts = footer_val.split("&&")
            text = parts[0].strip()
            icon_url = parts[1].strip() if len(parts) > 1 else None
            if interaction:
                text = ActionExecutor._replace_placeholders(text, interaction)
                if icon_url:
                    icon_url = ActionExecutor._replace_placeholders(icon_url, interaction)
            if not (icon_url and icon_url.strip().startswith("http")):
                icon_url = None
            embed.set_footer(text=text, icon_url=icon_url)
        if "author" in data:
            author_val = str(data["author"])
            parts = author_val.split("&&")
            name = parts[0].strip()
            icon_url = parts[1].strip() if len(parts) > 1 else None
            if interaction:
                name = ActionExecutor._replace_placeholders(name, interaction)
                if icon_url:
                    icon_url = ActionExecutor._replace_placeholders(icon_url, interaction)
            if not (icon_url and icon_url.strip().startswith("http")):
                icon_url = None
            embed.set_author(name=name, icon_url=icon_url)
        if "field" in data:
            raw_fields = data["field"]
            if isinstance(raw_fields, str):
                raw_fields = [raw_fields]
            for f in raw_fields:
                parts = str(f).split("&&")
                name = parts[0].strip()
                value = parts[1].strip() if len(parts) > 1 else "\u200b"
                inline = parts[2].strip().lower() == "true" if len(parts) > 2 else True
                embed.add_field(name=name, value=value, inline=inline)

        VISUAL_KEYS = {"title", "description", "thumbnail", "image", "footer", "author", "field"}
        has_visual = bool(VISUAL_KEYS & present)
        if not has_visual:
            return None

        return embed

    @staticmethod
    def _apply_text_transforms(text: str, var_map: Dict[str, str]) -> str:
        def _resolve(m: re.Match) -> str:
            func = m.group(1)
            inner = m.group(2).strip()
            val = var_map.get(inner, inner)
            if func == "lower":
                return val.lower()
            elif func == "upper":
                return val.upper()
            elif func == "title":
                return val.title()
            elif func == "capitalize":
                return val.capitalize()
            elif func == "len":
                return str(len(val))
            elif func == "strip":
                return val.strip()
            elif func == "replace":
                parts = inner.split(",", 2)
                if len(parts) == 3:
                    src_val = var_map.get(parts[0].strip(), parts[0].strip())
                    return src_val.replace(parts[1].strip(), parts[2].strip())
            return val

        return _TRANSFORM_RE.sub(_resolve, text)

    @staticmethod
    def _apply_random_variables(text: str) -> str:
        saved: Dict[str, str] = {}

        def _pick(options_text: str) -> str:
            options = [o for o in options_text.split("|") if o]
            return random.choice(options) if options else ""

        def _choice(m: re.Match) -> str:
            value = _pick(m.group(2))
            saved[m.group(1)] = value
            return value

        def _range_named(m: re.Match) -> str:
            lo, hi = int(m.group(2)), int(m.group(3))
            value = str(random.randint(min(lo, hi), max(lo, hi)))
            saved[m.group(1)] = value
            return value

        def _choose(m: re.Match) -> str:
            return _pick(m.group(1))

        def _range(m: re.Match) -> str:
            lo, hi = int(m.group(1)), int(m.group(2))
            return str(random.randint(min(lo, hi), max(lo, hi)))

        text = _RANDOM_CHOICE_RE.sub(_choice, text)
        text = _RANDOM_RANGE_NAMED_RE.sub(_range_named, text)
        text = _RANDOM_CHOOSE_RE.sub(_choose, text)
        text = _RANDOM_RANGE_RE.sub(_range, text)

        for name, value in saved.items():
            text = text.replace("{" + name + "}", value)

        return text

    @staticmethod
    def moderator_extras(member) -> Dict[str, str]:
        return {
            "moderator": member.mention,
            "moderator.mention": member.mention,
            "moderator.id": str(member.id),
            "moderator.name": member.name,
            "moderator.username": member.name,
            "moderator.display_name": member.display_name,
            "moderator.tag": str(member),
            "moderator.avatar": member.display_avatar.url,
            "moderator.bot": "yes" if member.bot else "no",
            "moderator.created_at": discord.utils.format_dt(member.created_at, "R"),
        }

    @staticmethod
    def punishment_extras(case: dict) -> Dict[str, str]:
        extras = {
            "punishment.case_id": str(case.get("case_id") or ""),
            "punishment.public_id": str(case.get("case_id") or ""),
            "punishment.type": case.get("type") or "",
            "punishment.reason": case.get("reason") or "No reason provided",
            "punishment.duration": case.get("duration") or "permanent",
        }
        member = case.get("member")
        extras.update(
            {
                "punishment.user": member.mention if member is not None else "N/A",
                "punishment.user.mention": member.mention if member is not None else "N/A",
                "punishment.user.id": str(member.id) if member is not None else "N/A",
                "punishment.user.name": member.name if member is not None else "N/A",
                "punishment.user.avatar": member.display_avatar.url
                if member is not None
                else "N/A",
            }
        )
        return extras

    @staticmethod
    async def economy_extras(bot, prefix: str, user_id: int) -> Dict[str, str]:
        try:
            from extensions.cogs.eco.helpers import get_balance  # Alfred: economy is Phase 6
        except ImportError:
            return {}

        bal = await get_balance(bot.db, user_id)
        wallet, bank = int(bal["wallet"]), int(bal["bank"])
        total = wallet + bank
        fields = {
            "balance": f"{total:,} coins",
            "bal": f"{total:,} coins",
            "wallet": f"{wallet:,} coins",
            "cash": f"{wallet:,} coins",
            "bank": f"{bank:,} coins",
            "networth": f"{total:,} coins",
            "raw_balance": str(total),
            "raw_bal": str(total),
            "raw_cash": str(wallet),
            "raw_bank": str(bank),
        }
        econ_prefix = prefix.replace("economy", "econ")
        extras: Dict[str, str] = {}
        for key, value in fields.items():
            extras[f"{prefix}.{key}"] = value
            extras[f"{econ_prefix}.{key}"] = value
        return extras

    @staticmethod
    async def streak_extras(bot, prefix: str, guild_id: int, user_id: int) -> Dict[str, str]:
        from datetime import datetime, timezone as _tz

        member_row = await bot.db.fetchrow(
            """SELECT current_streak, longest_streak, daily_messages,
                      daily_date, restores, unlocked
               FROM statistics.streak_members
               WHERE guild_id = $1 AND user_id = $2""",
            guild_id,
            user_id,
        )
        config_row = await bot.db.fetchrow(
            """SELECT daily_threshold, unlock_requirement
               FROM statistics.streak_configs WHERE guild_id = $1""",
            guild_id,
        )
        today = datetime.now(_tz.utc).date()
        daily = (
            int(member_row["daily_messages"])
            if member_row and member_row["daily_date"] == today
            else 0
        )
        fields = {
            "current": str(int(member_row["current_streak"])) if member_row else "0",
            "longest": str(int(member_row["longest_streak"])) if member_row else "0",
            "daily": str(daily),
            "threshold": str(int(config_row["daily_threshold"])) if config_row else "1",
            "unlock_requirement": str(int(config_row["unlock_requirement"])) if config_row else "0",
            "restores": str(int(member_row["restores"])) if member_row else "0",
            "unlocked": "Yes" if member_row and member_row["unlocked"] else "No",
        }
        extras: Dict[str, str] = {}
        for key, value in fields.items():
            extras[f"{prefix}.{key}"] = value
        return extras

    @staticmethod
    def _infer_bot(member):
        if member is None:
            return None
        guild = getattr(member, "guild", None)
        me = getattr(guild, "me", None)
        if me is None:
            return None
        try:
            return me._state._get_client()
        except AttributeError:
            return None

    @staticmethod
    async def replace_placeholders_async(
        text: str,
        source: Union[discord.Interaction, Context],
        target: Union[discord.Member, discord.User, None] = None,
        extras: Optional[Dict[str, str]] = None,
        bot=None,
    ) -> str:
        merged: Dict[str, str] = dict(extras or {})
        member = getattr(source, "author", None) or getattr(source, "user", None)

        if member is not None and "{moderator." in text:
            merged.update(ActionExecutor.moderator_extras(member))

        db_bot = bot or ActionExecutor._infer_bot(member) or ActionExecutor._infer_bot(target)
        if db_bot is not None:
            if member is not None and ("{economy." in text or "{econ." in text):
                merged.update(await ActionExecutor.economy_extras(db_bot, "economy", member.id))
            if target is not None and ("{target.economy." in text or "{target.econ." in text):
                merged.update(
                    await ActionExecutor.economy_extras(db_bot, "target.economy", target.id)
                )

            guild = getattr(member, "guild", None) or getattr(source, "guild", None)
            if guild is not None:
                if member is not None and "{streak." in text:
                    merged.update(
                        await ActionExecutor.streak_extras(db_bot, "streak", guild.id, member.id)
                    )
                if target is not None and "{target.streak." in text:
                    merged.update(
                        await ActionExecutor.streak_extras(
                            db_bot, "target.streak", guild.id, target.id
                        )
                    )

        return ActionExecutor._replace_placeholders(text, source, target=target, extras=merged)

    @staticmethod
    def _replace_placeholders(
        text: str,
        source: Union[discord.Interaction, Context],
        target: Union[discord.Member, discord.User, None] = None,
        extras: Optional[Dict[str, str]] = None,
    ) -> str:
        if not text:
            return ""

        text = ActionExecutor._apply_random_variables(text)

        if extras:
            for key, val in extras.items():
                if not isinstance(val, (discord.Member, discord.User)):
                    text = text.replace(f"{{{key}}}", str(val) if val is not None else "")

        now_utc = datetime.now(_UTC)
        now_ist = datetime.now(_IST)
        text = (
            text.replace("{date.utc_timestamp}", str(int(now_utc.timestamp())))
            .replace("{date.now}", now_ist.strftime("%B %d, %Y"))
            .replace("{date.now_proper}", now_ist.strftime("%A, %B %d, %Y"))
            .replace("{date.now_short}", now_ist.strftime("%m/%d/%Y"))
            .replace("{date.now_shorter}", now_ist.strftime("%m/%d/%y"))
            .replace("{time.now}", now_ist.strftime("%I:%M %p IST"))
            .replace("{time.now_military}", now_ist.strftime("%H:%M IST"))
            .replace("{date.utc_now}", now_utc.strftime("%B %d, %Y"))
            .replace("{date.utc_now_proper}", now_utc.strftime("%A, %B %d, %Y"))
            .replace("{date.utc_now_short}", now_utc.strftime("%m/%d/%Y"))
            .replace("{date.utc_now_shorter}", now_utc.strftime("%m/%d/%y"))
            .replace("{time.utc_now}", now_utc.strftime("%I:%M %p UTC"))
            .replace("{time.utc_now_military}", now_utc.strftime("%H:%M UTC"))
        )

        if isinstance(source, discord.Interaction):
            member = source.user
            guild = source.guild
            channel = source.channel
        elif hasattr(source, "author") and source.author:
            member = source.author
            guild = source.guild
            channel = source.channel
        else:
            member = None
            guild = getattr(source, "guild", None) if source else None
            channel = getattr(source, "channel", None) if source else None

        if not member and hasattr(source, "guild") and source.guild:
            member = source.guild.me

        if channel:
            cat_id = str(getattr(channel, "category_id", None) or "N/A")
            cat_name = getattr(getattr(channel, "category", None), "name", "N/A")
            text = (
                text.replace("{channel.name}", getattr(channel, "name", "") or "")
                .replace("{channel.id}", str(channel.id))
                .replace("{channel.mention}", getattr(channel, "mention", None) or str(channel.id))
                .replace("{channel.topic}", getattr(channel, "topic", None) or "N/A")
                .replace("{channel.type}", str(getattr(channel, "type", None) or "private"))
                .replace("{channel.category_id}", cat_id)
                .replace("{channel.category_name}", cat_name)
                .replace("{channel.position}", str(getattr(channel, "position", None) or 0))
                .replace(
                    "{channel.slowmode_delay}", str(getattr(channel, "slowmode_delay", None) or 0)
                )
            )

        user_obj = member or target
        if user_obj:
            u_avatar = getattr(user_obj, "display_avatar", None)
            u_avatar_url = u_avatar.url if u_avatar else ""
            u_g_avatar = getattr(user_obj, "guild_avatar", None)
            u_g_avatar_url = u_g_avatar.url if u_g_avatar else u_avatar_url

            text = (
                text.replace("{user.mention}", getattr(user_obj, "mention", str(user_obj.id)))
                .replace("{user.id}", str(user_obj.id))
                .replace("{user.name}", getattr(user_obj, "name", ""))
                .replace("{user}", str(user_obj))
                .replace("{user.tag}", getattr(user_obj, "discriminator", "0"))
                .replace("{user.avatar}", u_avatar_url)
                .replace("{user.guild_avatar}", u_g_avatar_url)
                .replace("{user.display_avatar}", u_avatar_url)
                .replace(
                    "{user.display_name}",
                    getattr(user_obj, "display_name", getattr(user_obj, "name", "")),
                )
                .replace("{user.bot}", "Yes" if getattr(user_obj, "bot", False) else "No")
                .replace(
                    "{user.created_at}",
                    discord.utils.format_dt(user_obj.created_at, style="R")
                    if getattr(user_obj, "created_at", None)
                    else "N/A",
                )
                .replace(
                    "{user.created_at_timestamp}",
                    str(int(user_obj.created_at.timestamp()))
                    if getattr(user_obj, "created_at", None)
                    else "0",
                )
            )

        if member is not None:
            mod_mention = getattr(member, "mention", None) or str(member)
            mod_name = getattr(member, "name", "")
            mod_display_name = getattr(member, "display_name", mod_name)
            mod_id = str(getattr(member, "id", ""))
            mod_tag = getattr(member, "discriminator", "0")
            mod_avatar = ""
            mod_avatar_obj = getattr(member, "display_avatar", None)
            if mod_avatar_obj is not None:
                mod_avatar = getattr(mod_avatar_obj, "url", "")

            for prefix in ("moderator", "author"):
                text = (
                    text.replace(f"{{{prefix}}}", mod_mention)
                    .replace(f"{{{prefix}.mention}}", mod_mention)
                    .replace(f"{{{prefix}.id}}", mod_id)
                    .replace(f"{{{prefix}.name}}", mod_name)
                    .replace(f"{{{prefix}.username}}", mod_name)
                    .replace(f"{{{prefix}.display_name}}", mod_display_name)
                    .replace(f"{{{prefix}.tag}}", mod_tag)
                    .replace(f"{{{prefix}.avatar}}", mod_avatar)
                    .replace(f"{{{prefix}.display_avatar}}", mod_avatar)
                )

        if target:
            t_avatar = getattr(target, "display_avatar", None)
            t_avatar_url = t_avatar.url if t_avatar else ""
            t_g_avatar = getattr(target, "guild_avatar", None)
            t_g_avatar_url = t_g_avatar.url if t_g_avatar else t_avatar_url

            text = (
                text.replace("{target.mention}", getattr(target, "mention", str(target.id)))
                .replace("{target.id}", str(target.id))
                .replace("{target.name}", getattr(target, "name", ""))
                .replace("{target}", str(target))
                .replace("{target.tag}", getattr(target, "discriminator", "0"))
                .replace("{target.avatar}", t_avatar_url)
                .replace("{target.guild_avatar}", t_g_avatar_url)
                .replace("{target.display_avatar}", t_avatar_url)
                .replace(
                    "{target.display_name}",
                    getattr(target, "display_name", getattr(target, "name", "")),
                )
                .replace("{target.bot}", "Yes" if getattr(target, "bot", False) else "No")
                .replace(
                    "{target.created_at}",
                    discord.utils.format_dt(target.created_at, style="R")
                    if getattr(target, "created_at", None)
                    else "N/A",
                )
                .replace(
                    "{target.created_at_timestamp}",
                    str(int(target.created_at.timestamp()))
                    if getattr(target, "created_at", None)
                    else "0",
                )
            )

        if not user_obj:
            bot_id = "1191399940014997584"
            text = (
                text.replace("{user.mention}", f"<@{bot_id}>")
                .replace("{user.id}", bot_id)
                .replace("{user.name}", "slug")
                .replace("{user}", f"<@{bot_id}>")
                .replace("{user.tag}", "0")
                .replace(
                    "{user.avatar}",
                    "https://cdn.discordapp.com/avatars/1191399940014997584/a_3d13eafe1f732c0a4d2a9840533589ee.gif",
                )
                .replace(
                    "{user.guild_avatar}",
                    "https://cdn.discordapp.com/avatars/1191399940014997584/a_3d13eafe1f732c0a4d2a9840533589ee.gif",
                )
                .replace(
                    "{user.display_avatar}",
                    "https://cdn.discordapp.com/avatars/1191399940014997584/a_3d13eafe1f732c0a4d2a9840533589ee.gif",
                )
                .replace("{user.display_name}", "slug")
                .replace("{user.bot}", "Yes")
                .replace("{user.created_at}", "N/A")
                .replace("{user.created_at_timestamp}", "0")
            )
        if user_obj and hasattr(user_obj, "joined_at") and user_obj.joined_at:
            text = text.replace(
                "{user.joined_at}", discord.utils.format_dt(user_obj.joined_at, style="R")
            ).replace("{user.joined_at_timestamp}", str(int(user_obj.joined_at.timestamp())))

        if user_obj and isinstance(user_obj, discord.Member) and guild:
            boost_since_fmt = (
                discord.utils.format_dt(user_obj.premium_since, style="R")
                if user_obj.premium_since
                else "N/A"
            )
            boost_since_ts = (
                str(int(user_obj.premium_since.timestamp())) if user_obj.premium_since else "N/A"
            )
            top_role = next((r for r in reversed(user_obj.roles) if r.id != guild.id), None)
            role_list = (
                " ".join(r.mention for r in reversed(user_obj.roles) if r.id != guild.id) or "N/A"
            )
            role_text_list = (
                ", ".join(r.name for r in reversed(user_obj.roles) if r.id != guild.id) or "N/A"
            )
            sorted_members = sorted(
                (m for m in guild.members if m.joined_at), key=lambda m: m.joined_at
            )
            join_pos = (sorted_members.index(user_obj) + 1) if user_obj in sorted_members else 0

            from bot.slug.compat import ordinal

            text = (
                text.replace("{user.boost}", "Yes" if user_obj.premium_since else "No")
                .replace("{user.boost_since}", boost_since_fmt)
                .replace("{user.boost_since_timestamp}", boost_since_ts)
                .replace("{user.color}", str(top_role.color) if top_role else "#000000")
                .replace("{user.top_role}", top_role.name if top_role else "N/A")
                .replace("{user.role_list}", role_list)
                .replace("{user.role_text_list}", role_text_list)
                .replace("{user.join_position}", str(join_pos))
                .replace("{user.join_position_suffix}", ordinal(join_pos))
            )

        if hasattr(member, "public_flags"):
            _BADGE_MAP = [
                ("staff", "Discord Staff"),
                ("partner", "Partnered Server Owner"),
                ("hypesquad", "HypeSquad Events"),
                ("bug_hunter", "Bug Hunter"),
                ("hypesquad_bravery", "HypeSquad Bravery"),
                ("hypesquad_brilliance", "HypeSquad Brilliance"),
                ("hypesquad_balance", "HypeSquad Balance"),
                ("early_supporter", "Early Supporter"),
                ("verified_bot_developer", "Verified Bot Developer"),
                ("active_developer", "Active Developer"),
            ]
            flags = member.public_flags
            icons, names = [], []
            for attr, label in _BADGE_MAP:
                if getattr(flags, attr, False):
                    emoji, name = label.split(" ", 1)
                    icons.append(emoji)
                    names.append(name)
            text = text.replace("{user.badges_icons}", " ".join(icons) or "N/A").replace(
                "{user.badges}", ", ".join(names) or "N/A"
            )

        if target:
            text = (
                text.replace("{target}", target.mention)
                .replace("{target.mention}", target.mention)
                .replace("{target.name}", target.name)
                .replace("{target.id}", str(target.id))
                .replace("{target.avatar}", target.display_avatar.url)
                .replace(
                    "{target.created_at}", discord.utils.format_dt(target.created_at, style="R")
                )
                .replace("{target.created_at_timestamp}", str(int(target.created_at.timestamp())))
            )
            if hasattr(target, "joined_at") and target.joined_at:
                text = text.replace(
                    "{target.joined_at}", discord.utils.format_dt(target.joined_at, style="R")
                ).replace("{target.joined_at_timestamp}", str(int(target.joined_at.timestamp())))
        else:
            text = (
                text.replace("{target}", "N/A")
                .replace("{target.mention}", "N/A")
                .replace("{target.name}", "N/A")
                .replace("{target.id}", "N/A")
                .replace("{target.avatar}", "")
            )

        if guild:
            features = ", ".join(guild.features) if guild.features else "N/A"
            afk_channel = guild.afk_channel.name if guild.afk_channel else "N/A"
            vanity = "/" + (guild.vanity_url_code or "none")
            text = (
                text.replace("{guild.name}", guild.name)
                .replace("{server.name}", guild.name)
                .replace("{server}", guild.name)
                .replace("{guild}", guild.name)
                .replace("{guild.id}", str(guild.id))
                .replace("{server.id}", str(guild.id))
                .replace("{guild.count}", str(guild.member_count or len(guild.members)))
                .replace("{server.count}", str(guild.member_count or len(guild.members)))
                .replace("{guild.shard}", str(guild.shard_id))
                .replace("{guild.owner_id}", str(guild.owner_id))
                .replace("{guild.created_at}", discord.utils.format_dt(guild.created_at, style="R"))
                .replace(
                    "{server.created_at}", discord.utils.format_dt(guild.created_at, style="R")
                )
                .replace("{guild.created_at_timestamp}", str(int(guild.created_at.timestamp())))
                .replace("{guild.emoji_count}", str(len(guild.emojis)))
                .replace("{guild.role_count}", str(len(guild.roles)))
                .replace("{guild.boost_count}", str(guild.premium_subscription_count))
                .replace("{server.boost_count}", str(guild.premium_subscription_count))
                .replace(
                    "{guild.boost_tier}",
                    str(guild.premium_tier) if guild.premium_tier else "No Level",
                )
                .replace(
                    "{server.boost_tier}",
                    str(guild.premium_tier) if guild.premium_tier else "No Level",
                )
                .replace("{guild.preferred_locale}", str(guild.preferred_locale))
                .replace("{guild.key_features}", features)
                .replace("{guild.icon}", guild.icon.url if guild.icon else "N/A")
                .replace("{server.icon}", guild.icon.url if guild.icon else "N/A")
                .replace("{guild.banner}", guild.banner.url if guild.banner else "N/A")
                .replace("{server.banner}", guild.banner.url if guild.banner else "N/A")
                .replace("{guild.splash}", guild.splash.url if guild.splash else "N/A")
                .replace(
                    "{guild.discovery}",
                    guild.discovery_splash.url if guild.discovery_splash else "N/A",
                )
                .replace("{guild.max_presences}", str(guild.max_presences or "N/A"))
                .replace("{guild.max_members}", str(guild.max_members or "N/A"))
                .replace(
                    "{guild.max_video_channel_users}",
                    str(getattr(guild, "max_video_channel_users", "N/A")),
                )
                .replace("{guild.afk_timeout}", str(guild.afk_timeout))
                .replace("{guild.afk_channel}", afk_channel)
                .replace("{guild.channels}", str(len(guild.channels)))
                .replace("{guild.channels_count}", str(len(guild.channels)))
                .replace("{guild.text_channels}", str(len(guild.text_channels)))
                .replace("{guild.text_channels_count}", str(len(guild.text_channels)))
                .replace("{guild.voice_channels}", str(len(guild.voice_channels)))
                .replace("{guild.voice_channels_count}", str(len(guild.voice_channels)))
                .replace("{guild.category_channels}", str(len(guild.categories)))
                .replace("{guild.category_channels_count}", str(len(guild.categories)))
                .replace("{guild.vanity}", vanity)
                .replace("{server.vanity}", vanity)
            )

            if guild.owner:
                text = (
                    text.replace("{guild.owner}", guild.owner.name)
                    .replace("{server.owner}", guild.owner.name)
                    .replace("{guild.owner.id}", str(guild.owner.id))
                    .replace("{server.owner.id}", str(guild.owner.id))
                    .replace("{guild.owner.mention}", guild.owner.mention)
                    .replace("{server.owner.mention}", guild.owner.mention)
                    .replace("{guild.owner.avatar}", guild.owner.display_avatar.url)
                    .replace("{server.owner.avatar}", guild.owner.display_avatar.url)
                )

        if extras:
            if "invites" in extras:
                text = text.replace("{invites}", str(extras["invites"]))
            if "inviter" in extras and isinstance(
                extras["inviter"], (discord.User, discord.Member)
            ):
                inv = extras["inviter"]
                inv_data = extras.get("inviter_data", {})
                text = (
                    text.replace("{inviter}", str(inv))
                    .replace("{inviter.mention}", inv.mention)
                    .replace("{inviter.name}", inv.name)
                    .replace("{inviter.id}", str(inv.id))
                    .replace("{inviter.avatar}", inv.display_avatar.url)
                    .replace("{invite.code}", str(inv_data.get("code", "N/A")))
                    .replace("{invite.uses}", str(inv_data.get("uses", "N/A")))
                )

        _func_vars: Dict[str, str] = {}
        if extras:
            _func_vars.update(
                {
                    k: str(v)
                    for k, v in extras.items()
                    if not isinstance(v, (discord.Member, discord.User))
                }
            )
        if member:
            _func_vars.update(
                {
                    "user.name": member.name,
                    "user.display_name": member.display_name,
                    "user.id": str(member.id),
                }
            )
        if target:
            _func_vars.update(
                {
                    "target.name": target.name,
                    "target.display_name": target.display_name,
                    "target.id": str(target.id),
                }
            )
        if guild:
            _func_vars.update(
                {
                    "guild.name": guild.name,
                    "server.name": guild.name,
                }
            )
        if channel:
            _func_vars.update(
                {
                    "channel.name": getattr(channel, "name", ""),
                }
            )
        if _func_vars:
            text = ActionExecutor._apply_text_transforms(text, _func_vars)

        text = ActionExecutor._process_conditionals(text, member=member, target=target, guild=guild)
        return text

    @staticmethod
    def _try_number(value: str) -> Optional[float]:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _is_truthy(value: str) -> bool:
        return value.strip().lower() not in ("", "false", "none", "n/a")

    @staticmethod
    def _compare_values(left: str, right: str, op: str) -> bool:
        l_num = ActionExecutor._try_number(left)
        r_num = ActionExecutor._try_number(right)
        l_val: Union[float, str] = l_num if l_num is not None and r_num is not None else left
        r_val: Union[float, str] = r_num if l_num is not None and r_num is not None else right
        try:
            if op == "==":
                return l_val == r_val
            if op == "!=":
                return l_val != r_val
            if op == ">=":
                return l_val >= r_val
            if op == "<=":
                return l_val <= r_val
            if op == ">":
                return l_val > r_val
            if op == "<":
                return l_val < r_val
        except TypeError:
            return False
        return False

    @staticmethod
    def _normalize_permission(name: str) -> str:
        s = name.strip().replace(" ", "_").replace("-", "_")
        if "_" not in s:
            s = re.sub(r"(?<!^)(?=[A-Z])", "_", s)
        return s.lower()

    @staticmethod
    def _condition_has_role(member, guild, role_ref: str) -> bool:
        if not member or not hasattr(member, "roles"):
            return False
        role_ref = role_ref.strip()
        m = re.match(r"<@&(\d+)>", role_ref)
        if m:
            role_id = int(m.group(1))
            return any(r.id == role_id for r in member.roles)
        if role_ref.isdigit():
            role_id = int(role_ref)
            return any(r.id == role_id for r in member.roles)
        name = role_ref.lstrip("@").lower()
        return any(r.name.lower() == name for r in member.roles)

    @staticmethod
    def _condition_has_permission(member, perm_ref: str) -> bool:
        if not member or not hasattr(member, "guild_permissions"):
            return False
        perm_key = ActionExecutor._normalize_permission(perm_ref)
        return bool(getattr(member.guild_permissions, perm_key, False))

    @staticmethod
    def _evaluate_condition(cond: str, member=None, target=None, guild=None) -> bool:
        cond = cond.strip()
        low = cond.lower()

        if low.startswith("user has role"):
            return ActionExecutor._condition_has_role(member, guild, cond[len("user has role") :])
        if low.startswith("user has permission"):
            return ActionExecutor._condition_has_permission(
                member, cond[len("user has permission") :]
            )
        if low.startswith("exists"):
            return ActionExecutor._is_truthy(cond[len("exists") :])
        if " contains " in low:
            idx = low.index(" contains ")
            left = cond[:idx].strip()
            right = cond[idx + len(" contains ") :].strip()
            return right.lower() in left.lower()

        for op in (">=", "<=", "==", "!=", ">", "<"):
            if op in cond:
                left, right = cond.split(op, 1)
                return ActionExecutor._compare_values(left.strip(), right.strip(), op)

        return ActionExecutor._is_truthy(cond)

    _IF_OPEN = re.compile(r"\{if:?\s*(.*?)\}", re.DOTALL)
    _COND_TAG = re.compile(
        r"\{if:?\s*(?P<if_cond>.*?)\}|\{elseif:?\s*(?P<elseif_cond>.*?)\}|\{else\}|\{/if\}|\{endif\}",
        re.DOTALL,
    )
    _MAX_CONDITIONAL_TAGS = 500
    _MAX_CONDITIONAL_DEPTH = 20

    @staticmethod
    def _parse_if_block(text: str, pos: int, first_cond: str, budget: list[int]):
        branches: list[tuple[Optional[str], str]] = []
        current_cond: Optional[str] = first_cond
        branch_start = pos
        depth = 0
        cursor = pos

        while True:
            m = ActionExecutor._COND_TAG.search(text, cursor)
            if not m or budget[0] <= 0:
                branches.append((current_cond, text[branch_start:]))
                return branches, len(text)
            budget[0] -= 1

            if m.group("if_cond") is not None:
                depth += 1
                cursor = m.end()
                continue

            if m.group(0) in ("{/if}", "{endif}"):
                if depth == 0:
                    branches.append((current_cond, text[branch_start : m.start()]))
                    return branches, m.end()
                depth -= 1
                cursor = m.end()
                continue

            if depth > 0:
                cursor = m.end()
                continue

            if m.group("elseif_cond") is not None:
                branches.append((current_cond, text[branch_start : m.start()]))
                current_cond = m.group("elseif_cond").strip()
                branch_start = m.end()
                cursor = m.end()
                continue

            branches.append((current_cond, text[branch_start : m.start()]))
            current_cond = None
            branch_start = m.end()
            cursor = m.end()

    @staticmethod
    def _process_conditionals(
        text: str, member=None, target=None, guild=None, _depth: int = 0, _budget=None
    ) -> str:
        if _budget is None:
            _budget = [ActionExecutor._MAX_CONDITIONAL_TAGS]
        if _depth > ActionExecutor._MAX_CONDITIONAL_DEPTH:
            return text

        out = []
        pos = 0
        while True:
            m = ActionExecutor._IF_OPEN.search(text, pos)
            if not m or _budget[0] <= 0:
                out.append(text[pos:])
                break
            _budget[0] -= 1

            out.append(text[pos : m.start()])
            cond = m.group(1).strip()
            branches, end_pos = ActionExecutor._parse_if_block(text, m.end(), cond, _budget)

            chosen = ""
            for branch_cond, body in branches:
                if branch_cond is None or ActionExecutor._evaluate_condition(
                    branch_cond, member, target, guild
                ):
                    chosen = body
                    break

            out.append(
                ActionExecutor._process_conditionals(
                    chosen, member, target, guild, _depth + 1, _budget
                )
            )
            pos = end_pos

        return "".join(out)

    @staticmethod
    def _build_embed_from_nested(
        embed_data: Dict[str, Any], interaction: discord.Interaction = None
    ) -> Optional[discord.Embed]:
        if not embed_data or not isinstance(embed_data, dict):
            return None
        try:
            if "color" in embed_data:
                c_val = embed_data["color"]
                if isinstance(c_val, int):
                    embed_data["color"] = c_val
                else:
                    c = str(c_val).replace("#", "")
                    try:
                        embed_data["color"] = int(c, 16)
                    except (ValueError, TypeError):
                        del embed_data["color"]

            if "timestamp" in embed_data and str(embed_data["timestamp"]).lower() == "true":
                embed_data["timestamp"] = discord.utils.utcnow().isoformat()

            if "thumbnail" in embed_data and isinstance(embed_data["thumbnail"], str):
                embed_data["thumbnail"] = {"url": embed_data["thumbnail"]}
            if "image" in embed_data and isinstance(embed_data["image"], str):
                embed_data["image"] = {"url": embed_data["image"]}
            if "footer" in embed_data and isinstance(embed_data["footer"], str):
                embed_data["footer"] = {"text": embed_data["footer"]}
            if "author" in embed_data and isinstance(embed_data["author"], str):
                embed_data["author"] = {"name": embed_data["author"]}

            if "field" in embed_data:
                fields = []
                raw_fields = embed_data.pop("field")
                if isinstance(raw_fields, str):
                    raw_fields = [raw_fields]
                for f in raw_fields:
                    parts = str(f).split("&&")
                    name = parts[0].strip()
                    value = parts[1].strip() if len(parts) > 1 else "\u200b"
                    inline = parts[2].strip().lower() == "true" if len(parts) > 2 else True
                    fields.append({"name": name, "value": value, "inline": inline})
                if "fields" in embed_data:
                    embed_data["fields"].extend(fields)
                else:
                    embed_data["fields"] = fields

            if interaction:

                def recursive_replace(obj):
                    if isinstance(obj, str):
                        return ActionExecutor._replace_placeholders(obj, interaction)
                    elif isinstance(obj, dict):
                        return {k: recursive_replace(v) for k, v in obj.items()}
                    elif isinstance(obj, list):
                        return [recursive_replace(i) for i in obj]
                    return obj

                embed_data = recursive_replace(embed_data)

            return discord.Embed.from_dict(embed_data)
        except (ValueError, TypeError, KeyError, discord.HTTPException):
            return None

    @staticmethod
    async def execute(
        interaction: discord.Interaction,
        action: Dict[str, Any],
        bot: Optional[discord.Client] = None,
    ):
        action_type = action.get("type", "").lower()
        data = action.get("data", {})

        if action_type == "response":
            await ActionExecutor._handle_response(interaction, data)
        elif action_type == "modal":
            await ActionExecutor._handle_modal(interaction, data)
        elif action_type == "role":
            await ActionExecutor._handle_role(interaction, data)
        elif action_type == "add_role":
            await ActionExecutor._handle_role(interaction, data, add=True)
        elif action_type == "remove_role":
            await ActionExecutor._handle_role(interaction, data, add=False)
        elif action_type.startswith(("mod.", "customdb.")):
            from bot.context import Context as BotContext
            from bot.slug.customcommand.actions import (
                ACTION_PERMISSIONS,
                check_permission,
                _dispatch_one,
            )

            ctx = await BotContext.from_interaction(interaction)
            if ctx.command is None:
                ctx.command = types.SimpleNamespace(qualified_name=action_type)
            needed_perm = ACTION_PERMISSIONS.get(action_type)
            if not needed_perm or not await check_permission(ctx, needed_perm):
                if not interaction.response.is_done():
                    await interaction.response.send_message(
                        f"You need the `{needed_perm or 'required'}` permission to trigger this action.",
                        ephemeral=True,
                    )
                return

            target = data.get("target", "")
            action_args = [target] + data.get("args", [])

            notice, case_data = await _dispatch_one(
                bot or interaction.client, ctx, action_type, action_args
            )

            if notice:
                if not interaction.response.is_done():
                    await interaction.response.send_message(notice, ephemeral=True)
                else:
                    await interaction.followup.send(notice, ephemeral=True)
            else:
                if not interaction.response.is_done():
                    await interaction.response.send_message(
                        "Action completed successfully.", ephemeral=True
                    )
        else:
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    f"Unknown action type: {action_type}", ephemeral=True
                )

    @staticmethod
    async def _handle_response(interaction: discord.Interaction, data: Dict[str, Any]):
        content = data.get("content")
        ephemeral = str(data.get("ephemeral", "false")).lower() == "true"

        if content:
            content = ActionExecutor._replace_placeholders(content, interaction)

        embeds = []
        embed_data = data.get("embed")
        if embed_data and isinstance(embed_data, dict):
            embed = ActionExecutor._build_embed_from_nested(embed_data, interaction)
            if embed:
                embeds.append(embed)

        if not embeds:
            embed = ActionExecutor._build_embed_from_flat_data(data, interaction)
            if embed:
                embeds.append(embed)

        if "container" in data:
            c_str = data["container"]
            script = f"{{container: {c_str}}}"
            from bot.slug.parser.parser import EmbedParser

            parser = EmbedParser()

            if interaction:
                script = ActionExecutor._replace_placeholders(script, interaction)

            response = parser.parse(script)
            if response.layout_view:
                if not interaction.response.is_done():
                    await interaction.response.send_message(
                        view=response.layout_view, ephemeral=ephemeral
                    )
                else:
                    await interaction.followup.send(view=response.layout_view, ephemeral=ephemeral)
                return

        if "layout_view" in data:
            view = data["layout_view"]
            if not interaction.response.is_done():
                await interaction.response.send_message(view=view, ephemeral=ephemeral)
            else:
                await interaction.followup.send(view=view, ephemeral=ephemeral)
            return

        if not interaction.response.is_done():
            await interaction.response.send_message(
                content=content, embeds=embeds, ephemeral=ephemeral
            )
        else:
            await interaction.followup.send(content=content, embeds=embeds, ephemeral=ephemeral)

    @staticmethod
    async def _handle_role(
        interaction: discord.Interaction, data: Dict[str, Any], add: bool = True
    ):
        raw_ids = data.get("ids") or data.get("id")
        role_ids = []

        if raw_ids:
            s_ids = str(raw_ids)
            if "," in s_ids:
                role_ids.extend([x.strip() for x in s_ids.split(",") if x.strip()])
            else:
                if s_ids.strip():
                    role_ids.append(s_ids.strip())

        if not role_ids:
            if not interaction.response.is_done():
                await interaction.response.send_message("No role ID provided.", ephemeral=True)
            return

        guild = interaction.guild
        if not guild:
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "This command can only be used in a server.", ephemeral=True
                )
            return

        member = interaction.user
        if not isinstance(member, discord.Member):
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "Could not verify member status.", ephemeral=True
                )
            return

        roles_to_process = []
        for rid in role_ids:
            try:
                clean_id = str(rid).strip()
                if not clean_id.isdigit():
                    continue
                r = guild.get_role(int(clean_id))
                if r:
                    roles_to_process.append(r)
            except:
                continue

        if not roles_to_process:
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    f"Roles not found (IDs: {role_ids})", ephemeral=True
                )
            return

        added_roles = []
        removed_roles = []

        try:
            msg_parts = []

            for role in roles_to_process:
                if role in member.roles:
                    await member.remove_roles(role, reason="Embed Interaction")
                    removed_roles.append(role)
                    msg_parts.append(f"Removed {role.mention}")
                else:
                    # Alfred: no dangerous permissions (admin, ban, manage roles, ...).
                    from bot.slug.compat import SafeRole

                    if SafeRole._is_dangerous(role) or not role.is_assignable():
                        continue
                    await member.add_roles(role, reason="Embed Interaction")
                    added_roles.append(role)
                    msg_parts.append(f"Added {role.mention}")

            response_content = data.get("content")

            embeds = []
            embed_data = data.get("embed")
            if embed_data and isinstance(embed_data, dict):
                embed = ActionExecutor._build_embed_from_nested(embed_data, interaction)
                if embed:
                    embeds.append(embed)

            if not embeds:
                embed = ActionExecutor._build_embed_from_flat_data(data, interaction)
                if embed:
                    embeds.append(embed)

            final_msg = response_content if response_content else "\n".join(msg_parts)
            if response_content:
                final_msg = ActionExecutor._replace_placeholders(final_msg, interaction)

            ephemeral = str(data.get("ephemeral", "false")).lower() == "true"

            view_kwarg = discord.utils.MISSING
            if "container" in data:
                c_str = data["container"]
                if isinstance(c_str, list):
                    c_str = c_str[0]
                if isinstance(c_str, str):
                    script = f"{{container: {c_str}}}"
                    from bot.slug.parser.parser import EmbedParser

                    parser = EmbedParser()

                    if interaction:
                        script = ActionExecutor._replace_placeholders(script, interaction)

                    container_response = parser.parse(script)
                    if container_response.layout_view:
                        view_kwarg = container_response.layout_view

            if view_kwarg is not discord.utils.MISSING:
                if not interaction.response.is_done():
                    await interaction.response.send_message(view=view_kwarg, ephemeral=ephemeral)
                else:
                    await interaction.followup.send(view=view_kwarg, ephemeral=ephemeral)
            else:
                if not interaction.response.is_done():
                    await interaction.response.send_message(
                        content=final_msg, embeds=embeds, ephemeral=ephemeral
                    )
                else:
                    await interaction.followup.send(
                        content=final_msg, embeds=embeds, ephemeral=ephemeral
                    )

        except discord.Forbidden:
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "I do not have permission to manage roles.", ephemeral=True
                )
        except Exception as e:
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    f"Failed to manage role: {e}", ephemeral=True
                )

    @staticmethod
    async def execute_script(
        script: str,
        interaction: discord.Interaction,
        inputs: Dict[str, str] = None,
        bot: Optional[discord.Client] = None,
        target_channel: Optional[discord.abc.Messageable] = None,
    ):
        if inputs is None:
            inputs = {}

        for key, val in inputs.items():
            # Alfred: neutralise braces so user input can't add template actions.
            val = str(val).replace("{", chr(0x2774)).replace("}", chr(0x2775))
            script = script.replace(f"{{inputs.{key}}}", val)
            script = script.replace(f"{{{key}}}", val)

        script = ActionExecutor._replace_placeholders(script, interaction)

        from bot.slug.parser.parser import EmbedParser

        parser = EmbedParser()
        response = parser.parse(script)

        if response.layout_view:
            if target_channel:
                if not interaction.response.is_done():
                    await interaction.response.send_message("Submitted!", ephemeral=True)
                await target_channel.send(view=response.layout_view)
            else:
                if not interaction.response.is_done():
                    await interaction.response.send_message(
                        view=response.layout_view, ephemeral=True
                    )
                else:
                    await interaction.followup.send(view=response.layout_view, ephemeral=True)
        elif response.content or response.embeds or response.view:
            view = response.view or discord.utils.MISSING

            if target_channel:
                if not interaction.response.is_done():
                    await interaction.response.send_message("Submitted!", ephemeral=True)

                await target_channel.send(
                    content=response.content, embeds=response.embeds, view=view
                )
            else:
                if not interaction.response.is_done():
                    await interaction.response.send_message(
                        content=response.content, embeds=response.embeds, view=view, ephemeral=True
                    )
                else:
                    await interaction.followup.send(
                        content=response.content, embeds=response.embeds, view=view, ephemeral=True
                    )

        for action in response.extra_actions:
            await ActionExecutor.execute(interaction, action, bot)

    @staticmethod
    def _reconstruct_script_from_data(data: Dict[str, Any]) -> str:
        parts = []
        content = data.get("content", "")
        if content:
            parts.append(content)

        for key in (
            "title",
            "description",
            "url",
            "color",
            "thumbnail",
            "image",
            "timestamp",
            "footer",
            "author",
        ):
            if key in data:
                parts.append(f"{{{key}: {data[key]}}}")

        if "field" in data:
            raw_fields = data["field"]
            if isinstance(raw_fields, str):
                raw_fields = [raw_fields]
            for f in raw_fields:
                parts.append(f"{{field: {f}}}")

        if "container" in data:
            parts.append(f"{{container: {data['container']}}}")

        for key in ("role", "add_role", "remove_role"):
            if key in data:
                parts.append(f"{{{key}: {data[key]}}}")

        return "".join(parts)

    @staticmethod
    async def _handle_modal(interaction: discord.Interaction, data: Dict[str, Any]):
        title = data.get("title", "Modal")
        custom_id = data.get("id", f"modal_{interaction.id}")

        start_input = data.get("input", {})
        inputs = [start_input] if isinstance(start_input, dict) else start_input
        if not inputs and not "attachment" in data:
            inputs = [{"label": "Input", "style": "short", "id": "input_0", "required": "true"}]

        target_channel_id = None

        if "channel" in data:
            c_val = str(data["channel"]).strip()
            if c_val.isdigit():
                target_channel_id = int(c_val)

        if not target_channel_id:
            attachments = data.get("attachment")
            if attachments:
                if isinstance(attachments, str):
                    attachments = [attachments]
                for att in attachments:
                    if str(att).isdigit():
                        target_channel_id = int(att)
                        break

        class DynamicModal(Modal, title=title):
            def __init__(self, target_channel_id=None, **kwargs):
                super().__init__(**kwargs)
                self.submission_action = None
                self.target_channel_id = target_channel_id

            async def on_submit(self, interaction: discord.Interaction):
                input_values = {}
                for child in self.children:
                    if isinstance(child, TextInput):
                        input_values[child.custom_id] = child.value

                target_channel = None
                if self.target_channel_id and interaction.guild:
                    target_channel = interaction.guild.get_channel(self.target_channel_id)

                if target_channel:
                    try:
                        summary_embed = discord.Embed(title=self.title, color=discord.Color.green())
                        summary_embed.set_author(
                            name=interaction.user.display_name,
                            icon_url=interaction.user.display_avatar.url,
                        )
                        summary_embed.set_footer(text=f"User ID: {interaction.user.id}")
                        summary_embed.timestamp = discord.utils.utcnow()

                        for child in self.children:
                            if isinstance(child, TextInput):
                                val = child.value
                                if not val:
                                    val = "None"
                                summary_embed.add_field(
                                    name=str(child.label), value=val, inline=False
                                )

                        await target_channel.send(embed=summary_embed)
                    except discord.HTTPException:
                        pass

                if self.submission_action and isinstance(self.submission_action, dict):
                    script = ActionExecutor._reconstruct_script_from_data(self.submission_action)
                    if script.strip():
                        await ActionExecutor.execute_script(
                            script, interaction, input_values, interaction.client
                        )
                    else:
                        if not interaction.response.is_done():
                            await interaction.response.send_message("Submitted!", ephemeral=True)
                else:
                    if not interaction.response.is_done():
                        await interaction.response.send_message("Submitted!", ephemeral=True)

        modal = DynamicModal(target_channel_id=target_channel_id, timeout=None, custom_id=custom_id)

        for idx, inp in enumerate(inputs):
            style_str = inp.get("style", "short").lower()

            if style_str == "file":
                continue

            style = (
                discord.TextStyle.paragraph if style_str == "paragraph" else discord.TextStyle.short
            )

            ti = TextInput(
                label=inp.get("label", f"Input {idx + 1}"),
                style=style,
                custom_id=inp.get("id", f"input_{idx}"),
                placeholder=inp.get("placeholder"),
                required=str(inp.get("required", "true")).lower() == "true",
            )
            modal.add_item(ti)

        if len(modal.children) == 0:
            modal.add_item(TextInput(label="Input", custom_id="input_0"))

        on_submit_data = data.get("on_submit")
        if on_submit_data:
            modal.submission_action = on_submit_data

        await interaction.response.send_modal(modal)
