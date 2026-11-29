# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import json

from cogs.setup.modules._header import *
from cogs.setup.models import GiveawayFlags, GreedyPrize, RoleListConverter
from cogs.setup.giveaway_feature import GIVEAWAY_EMOJI, _member_meets_requirements


class GiveawayMixin(MixinMeta):
    async def _reaction_giveaway(self, message_id: int):
        key = f"giveaway:{message_id}:data"
        data = await self.bot.redis.get(key)
        if data == "0":
            return None
        if data:
            gw = json.loads(data)
        else:
            row = await self.bot.db.fetchrow(
                "SELECT * FROM public.giveaways WHERE message_id = $1", message_id
            )
            if not row:
                await self.bot.redis.set(key, "0", ex=300)
                return None
            gw = dict(row)
            if isinstance(gw.get("ends_at"), datetime):
                gw["ends_at"] = gw["ends_at"].isoformat()
            if isinstance(gw.get("starts_at"), datetime):
                gw["starts_at"] = gw["starts_at"].isoformat()
            await self.bot.redis.set(key, json.dumps(gw, default=str), ex=60)
        if not gw.get("use_reaction") or gw.get("ended") or not gw.get("started"):
            return None
        return gw

    @Cog.listener("on_raw_reaction_add")
    async def _giveaway_reaction_add(self, payload: discord.RawReactionActionEvent):
        if not payload.guild_id or payload.user_id == self.bot.user.id:
            return
        gw = await self._reaction_giveaway(payload.message_id)
        if not gw:
            return
        gw_emoji = str(gw.get("emoji")) if gw.get("emoji") else GIVEAWAY_EMOJI
        emoji_str = str(payload.emoji)
        emoji_name = getattr(payload.emoji, "name", "")
        if emoji_str != gw_emoji and emoji_str != GIVEAWAY_EMOJI and emoji_name != "tada":
            return
        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return
        member = payload.member or guild.get_member(payload.user_id)
        if not member:
            try:
                member = await guild.fetch_member(payload.user_id)
            except Exception:
                return
        if member.bot:
            return
        if not await _member_meets_requirements(self.bot, gw, member):
            return
        await self.bot.db.execute(
            "INSERT INTO public.giveaway_entrants (message_id, user_id) VALUES ($1, $2) "
            "ON CONFLICT (message_id, user_id) DO NOTHING",
            payload.message_id,
            payload.user_id,
        )

    @Cog.listener("on_raw_reaction_remove")
    async def _giveaway_reaction_remove(self, payload: discord.RawReactionActionEvent):
        if str(payload.emoji) != GIVEAWAY_EMOJI:
            return
        gw = await self._reaction_giveaway(payload.message_id)
        if not gw:
            return
        await self.bot.db.execute(
            "DELETE FROM public.giveaway_entrants WHERE message_id = $1 AND user_id = $2",
            payload.message_id,
            payload.user_id,
        )

    @hybrid_group(
        name="giveaway",
        aliases=["gw"],
        description="Manage giveaways in your server",
        invoke_without_command=True,
    )
    async def giveaway(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @giveaway.command(
        name="create",
        aliases=["start", "gcreate"],
        description="Start a giveaway with your provided duration, winners and prize description",
    )
    @FakePerms("manage_guild")
    async def giveaway_create(
        self,
        ctx: Context,
        channel: discord.TextChannel,
        time: str,
        winners: int,
        prize: GreedyPrize,
        *,
        flags: GiveawayFlags,
    ):

        try:
            duration = await Duration().convert(ctx, time)
        except Exception as e:
            return await ctx.error(str(e))

        starts_at = None
        if flags.schedule:
            try:
                start_dur_delta = await Duration().convert(ctx, flags.schedule)
                starts_at = datetime.now(timezone.utc) + start_dur_delta
            except Exception as e:
                return await ctx.error(str(e))

        ends_at = (starts_at if starts_at else datetime.now(timezone.utc)) + duration

        title = await ctx.tr("config.giveaway.embed_title", prize=prize)
        ends_label = await ctx.tr("config.giveaway.label_ends")
        host_label = await ctx.tr("config.giveaway.label_host")
        winners_label = await ctx.tr("config.giveaway.label_winners")
        starts_label = await ctx.tr("config.giveaway.label_starts")
        embed = discord.Embed(
            title=title,
            description=f"> {ends_label} <t:{int(ends_at.timestamp())}:f> (<t:{int(ends_at.timestamp())}:R>)\n> {host_label} <@{ctx.author.id}>\n> {winners_label} {winners}",
            color=COLORS.NEUTRAL,
        )
        embed.set_author(
            name=ctx.guild.name, icon_url=ctx.guild.icon.url if ctx.guild.icon else None
        )
        if starts_at:
            embed.description = (
                f"> {starts_label} <t:{int(starts_at.timestamp())}:R>\n" + embed.description
            )
        embed.set_thumbnail(url=ctx.guild.icon.url if ctx.guild.icon else None)

        entries_label = await ctx.tr("config.giveaway.label_entries")
        bonus_label = await ctx.tr("config.giveaway.label_bonus")
        role_label = await ctx.tr("config.giveaway.label_role")
        messages_label = await ctx.tr("config.giveaway.label_messages")
        level_label = await ctx.tr("config.giveaway.label_level")
        invites_label = await ctx.tr("config.giveaway.label_invites")
        ignore_label = await ctx.tr("config.giveaway.label_ignore")
        stats = [] if flags.reaction else [f"{entries_label}\n0"]
        if flags.bonus:
            bonus_mentions = ", ".join(f"<@&{r.id}>" for r in flags.bonus)
            stats.append(f"{bonus_label}\n{bonus_mentions}")
        if flags.role:
            stats.append(f"{role_label}\n<@&{flags.role.id}>")
        if flags.messages:
            stats.append(f"{messages_label}\n{flags.messages}")
        if flags.level:
            stats.append(f"{level_label}\n{flags.level}")
        if flags.invites:
            stats.append(f"{invites_label}\n{flags.invites}")
        if flags.ignore:
            stats.append(f"{ignore_label}\n<@&{flags.ignore.id}>")
        for i in range(0, len(stats), 3):
            group = stats[i : i + 3]
            for stat in group:
                lines = stat.split("\n")
                embed.add_field(name=lines[0], value=lines[1], inline=True)

        view = None
        if not flags.reaction:
            view = GiveawayView(self.bot)
            if starts_at:
                for child in view.children:
                    if child.custom_id == "giveaway_join":
                        child.disabled = True

        gw_started_banner = await ctx.tr("config.giveaway.banner_started")
        gw_scheduled_banner = await ctx.tr("config.giveaway.banner_scheduled")
        msg = await channel.send(
            content=gw_started_banner if not starts_at else gw_scheduled_banner,
            embed=embed,
            view=view,
        )

        if flags.reaction and not starts_at:
            try:
                await msg.add_reaction("🎉")
            except discord.HTTPException:
                pass

        bonus_role_ids = [r.id for r in flags.bonus] if flags.bonus else None
        bonus_role_multipliers = [2] * len(bonus_role_ids) if bonus_role_ids else None

        await self.bot.db.execute(
            """INSERT INTO public.giveaways (
                message_id, channel_id, guild_id, host_id, winners, prize, starts_at, started, ends_at, 
                req_role_id, req_bonus_role_id, req_messages, req_level, req_invites, req_ignore_role_id, 
                dm_winners, use_reaction, bonus_role_ids, bonus_role_multipliers
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19)""",
            msg.id,
            channel.id,
            ctx.guild.id,
            ctx.author.id,
            winners,
            prize,
            starts_at,
            not bool(starts_at),
            ends_at,
            flags.role.id if flags.role else None,
            flags.bonus[0].id if flags.bonus else None,
            flags.messages,
            flags.level,
            flags.invites,
            flags.ignore.id if flags.ignore else None,
            flags.dm,
            flags.reaction,
            bonus_role_ids,
            bonus_role_multipliers,
        )

        await ctx.approve(
            await ctx.tr("config.giveaway.scheduled", channel=channel.mention)
            if starts_at
            else await ctx.tr("config.giveaway.started", channel=channel.mention)
        )

    @giveaway.command(
        name="delete",
        description="Delete a giveaway",
    )
    @FakePerms("manage_guild")
    async def giveaway_delete(
        self,
        ctx: Context,
        message: discord.Message,
    ):
        msg_id = message.id
        gw = await self.bot.db.fetchrow(
            "SELECT channel_id FROM public.giveaways WHERE message_id = $1 AND guild_id = $2",
            msg_id,
            ctx.guild.id,
        )
        if not gw:
            return await ctx.error(await ctx.tr("config.giveaway.not_found"))

        await self.bot.db.execute("DELETE FROM public.giveaways WHERE message_id = $1", msg_id)
        await self.bot.db.execute(
            "DELETE FROM public.giveaway_entrants WHERE message_id = $1", msg_id
        )

        channel = ctx.guild.get_channel(gw["channel_id"])
        if channel:
            try:
                msg = await channel.fetch_message(msg_id)
                await msg.delete()
            except discord.NotFound:
                pass

        await ctx.approve(await ctx.tr("config.giveaway.deleted"))

    @giveaway.group(
        name="edit",
        description="Edit a giveaway's settings",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def giveaway_edit(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @giveaway_edit.command(
        name="duration",
        description="Edit the duration of a giveaway",
    )
    @FakePerms("manage_guild")
    async def giveaway_edit_duration(
        self,
        ctx: Context,
        message: discord.Message,
        duration: str,
    ):
        msg_id = message.id
        gw = await self.bot.db.fetchrow(
            "SELECT channel_id FROM public.giveaways WHERE message_id = $1 AND guild_id = $2 AND ended = FALSE",
            msg_id,
            ctx.guild.id,
        )
        if not gw:
            return await ctx.error(await ctx.tr("config.giveaway.not_found_or_ended"))

        try:
            dur_delta = await Duration().convert(ctx, duration)
        except Exception as e:
            return await ctx.error(str(e))

        ends_at = datetime.now(timezone.utc) + dur_delta
        await self.bot.db.execute(
            "UPDATE public.giveaways SET ends_at = $1 WHERE message_id = $2", ends_at, msg_id
        )
        await self.bot.redis.delete(f"giveaway:{msg_id}:data")

        ends_label = await ctx.tr("config.giveaway.label_ends")
        channel = ctx.guild.get_channel(gw["channel_id"])
        if channel:
            try:
                msg = await channel.fetch_message(msg_id)
                embed = msg.embeds[0]
                desc = embed.description.split("\n")
                for i, line in enumerate(desc):
                    if line.lstrip("> ").startswith(ends_label):
                        desc[i] = (
                            f"> {ends_label} <t:{int(ends_at.timestamp())}:f> (<t:{int(ends_at.timestamp())}:R>)"
                        )
                        break
                embed.description = "\n".join(desc)
                await msg.edit(embed=embed)
            except discord.NotFound:
                pass

        await ctx.approve(
            await ctx.tr("config.giveaway.duration_updated", timestamp=int(ends_at.timestamp()))
        )

    @giveaway_edit.command(
        name="host",
        description="Edit the host of a giveaway",
    )
    @FakePerms("manage_guild")
    async def giveaway_edit_host(
        self,
        ctx: Context,
        message: discord.Message,
        host: discord.Member,
    ):
        msg_id = message.id
        gw = await self.bot.db.fetchrow(
            "SELECT channel_id FROM public.giveaways WHERE message_id = $1 AND guild_id = $2 AND ended = FALSE",
            msg_id,
            ctx.guild.id,
        )
        if not gw:
            return await ctx.error(await ctx.tr("config.giveaway.not_found_or_ended"))

        await self.bot.db.execute(
            "UPDATE public.giveaways SET host_id = $1 WHERE message_id = $2", host.id, msg_id
        )
        await self.bot.redis.delete(f"giveaway:{msg_id}:data")

        host_label = await ctx.tr("config.giveaway.label_host")
        channel = ctx.guild.get_channel(gw["channel_id"])
        if channel:
            try:
                msg = await channel.fetch_message(msg_id)
                embed = msg.embeds[0]
                desc = embed.description.split("\n")
                for i, line in enumerate(desc):
                    if line.lstrip("> ").startswith(host_label):
                        desc[i] = f"> {host_label} <@{host.id}>"
                        break
                embed.description = "\n".join(desc)
                await msg.edit(embed=embed)
            except discord.NotFound:
                pass

        await ctx.approve(await ctx.tr("config.giveaway.host_updated", host=host.mention))

    @giveaway_edit.command(
        name="price",
        description="Edit the prize of a giveaway",
    )
    @FakePerms("manage_guild")
    async def giveaway_edit_price(
        self,
        ctx: Context,
        message: discord.Message,
        *,
        price: str,
    ):
        msg_id = message.id
        gw = await self.bot.db.fetchrow(
            "SELECT channel_id FROM public.giveaways WHERE message_id = $1 AND guild_id = $2 AND ended = FALSE",
            msg_id,
            ctx.guild.id,
        )
        if not gw:
            return await ctx.error(await ctx.tr("config.giveaway.not_found_or_ended"))

        await self.bot.db.execute(
            "UPDATE public.giveaways SET prize = $1 WHERE message_id = $2", price, msg_id
        )
        await self.bot.redis.delete(f"giveaway:{msg_id}:data")

        channel = ctx.guild.get_channel(gw["channel_id"])
        if channel:
            try:
                msg = await channel.fetch_message(msg_id)
                embed = msg.embeds[0]
                embed.title = await ctx.tr("config.giveaway.embed_title", prize=price)
                await msg.edit(embed=embed)
            except discord.NotFound:
                pass

        await ctx.approve(await ctx.tr("config.giveaway.prize_updated"))

    @giveaway_edit.command(
        name="winners",
        description="Edit the number of winners of a giveaway",
    )
    @FakePerms("manage_guild")
    async def giveaway_edit_winners(
        self,
        ctx: Context,
        message: discord.Message,
        winners: int,
    ):
        msg_id = message.id
        gw = await self.bot.db.fetchrow(
            "SELECT channel_id FROM public.giveaways WHERE message_id = $1 AND guild_id = $2 AND ended = FALSE",
            msg_id,
            ctx.guild.id,
        )
        if not gw:
            return await ctx.error(await ctx.tr("config.giveaway.not_found_or_ended"))

        await self.bot.db.execute(
            "UPDATE public.giveaways SET winners = $1 WHERE message_id = $2", winners, msg_id
        )
        await self.bot.redis.delete(f"giveaway:{msg_id}:data")

        winners_label = await ctx.tr("config.giveaway.label_winners")
        channel = ctx.guild.get_channel(gw["channel_id"])
        if channel:
            try:
                msg = await channel.fetch_message(msg_id)
                embed = msg.embeds[0]
                desc = embed.description.split("\n")
                for i, line in enumerate(desc):
                    if line.lstrip("> ").startswith(winners_label):
                        desc[i] = f"> {winners_label} {winners}"
                        break
                embed.description = "\n".join(desc)
                await msg.edit(embed=embed)
            except discord.NotFound:
                pass

        await ctx.approve(await ctx.tr("config.giveaway.winners_updated", winners=winners))

    @giveaway.command(
        name="end",
        aliases=["gend"],
        description="End an active giveaway early",
    )
    @FakePerms("manage_guild")
    async def giveaway_end(
        self,
        ctx: Context,
        message: discord.Message,
    ):
        from cogs.setup.giveaway_feature import end_giveaway

        msg_id = message.id
        gw = await self.bot.db.fetchrow(
            "SELECT ended FROM public.giveaways WHERE message_id = $1 AND guild_id = $2",
            msg_id,
            ctx.guild.id,
        )

        if not gw:
            return await ctx.error(await ctx.tr("config.giveaway.not_found"))
        if gw["ended"]:
            return await ctx.error(await ctx.tr("config.giveaway.already_ended"))

        await end_giveaway(self.bot, msg_id)
        await ctx.approve(await ctx.tr("config.giveaway.ended"))

    @giveaway.command(
        name="list",
        aliases=["glist"],
        description="List all giveaways in the server",
    )
    async def giveaway_list(
        self,
        ctx: Context,
    ):
        gws = await self.bot.db.fetch(
            "SELECT message_id, prize, ends_at, ended, started, starts_at, winners, host_id FROM public.giveaways WHERE guild_id = $1 ORDER BY ends_at DESC",
            ctx.guild.id,
        )
        if not gws:
            return await ctx.error(await ctx.tr("config.giveaway.list_empty"))

        status_ended = await ctx.tr("config.giveaway.status_ended")
        status_scheduled = await ctx.tr("config.giveaway.status_scheduled")
        status_active = await ctx.tr("config.giveaway.status_active")
        winners_word = await ctx.tr("config.giveaway.list_winners_label")
        status_word = await ctx.tr("config.giveaway.list_status_label")

        lines = []
        for gw in gws:
            jump_url = f"https://discord.com/channels/{ctx.guild.id}/{gw['message_id']}"
            if gw["ended"]:
                status = status_ended
                time_str = f"<t:{int(gw['ends_at'].timestamp())}:R>"
            elif not gw["started"]:
                status = status_scheduled
                time_str = f"<t:{int(gw['starts_at'].timestamp())}:R>"
            else:
                status = status_active
                time_str = f"<t:{int(gw['ends_at'].timestamp())}:R>"

            lines.append(
                f"[`{gw['message_id']}`]({jump_url}) | **{gw['prize']}** | {time_str} | {gw['winners']} {winners_word} | <@{gw['host_id']}> - {status_word} {status}"
            )

        list_title = await ctx.tr("config.giveaway.list_title", guild=ctx.guild.name)
        pages = []
        for i in range(0, len(lines), 10):
            chunk = lines[i : i + 10]
            embed = discord.Embed(
                title=list_title, description="\n".join(chunk), color=COLORS.NEUTRAL
            )
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages)
        await paginator.start()

    @giveaway.command(
        name="reroll",
        aliases=["greroll"],
        description="Reroll a specified number of winners for the giveaway",
    )
    @FakePerms("manage_guild")
    async def giveaway_reroll(
        self,
        ctx: Context,
        message: discord.Message,
        winners: int = 1,
    ):
        from cogs.setup.giveaway_feature import reroll_giveaway

        msg_id = message.id
        gw = await self.bot.db.fetchrow(
            "SELECT channel_id FROM public.giveaways WHERE message_id = $1 AND guild_id = $2 AND ended = TRUE",
            msg_id,
            ctx.guild.id,
        )

        if not gw:
            return await ctx.error(await ctx.tr("config.giveaway.not_found_or_active"))

        await reroll_giveaway(self.bot, msg_id, gw["channel_id"], winners)
        await ctx.approve(await ctx.tr("config.giveaway.rerolled", winners=winners))

    @giveaway.group(
        name="requirements",
        description="Manage a giveaway's requirements",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def giveaway_requirements(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @staticmethod
    def _req_field(flag: str, val) -> tuple[str, str]:
        name = flag.capitalize()
        if flag in ("role", "bonus", "ignore"):
            if isinstance(val, list):
                return name, ", ".join(f"<@&{x}>" for x in val)
            return name, f"<@&{val}>"
        return name, str(val)

    async def _sync_req_embed(self, ctx: Context, channel_id: int, msg_id: int, flag: str, val):
        channel = ctx.guild.get_channel(channel_id)
        if not channel:
            return
        try:
            msg = await channel.fetch_message(msg_id)
        except discord.NotFound:
            return
        if not msg.embeds:
            return
        embed = msg.embeds[0]
        name, value = self._req_field(flag, val) if val is not None else (flag.capitalize(), None)

        idx = next((i for i, f in enumerate(embed.fields) if f.name.lower() == name.lower()), None)
        if val is None:
            if idx is not None:
                embed.remove_field(idx)
        else:
            if idx is None:
                embed.add_field(name=name, value=value, inline=True)
            else:
                embed.set_field_at(idx, name=name, value=value, inline=True)
        try:
            await msg.edit(embed=embed)
        except discord.HTTPException:
            pass

    @giveaway_requirements.command(
        name="add",
        description="Add a new requirement to the giveaway",
    )
    @FakePerms("manage_guild")
    async def giveaway_requirements_add(
        self,
        ctx: Context,
        message: discord.Message,
        flag: str,
        *,
        input: str,
    ):
        msg_id = message.id
        gw = await self.bot.db.fetchrow(
            "SELECT ended, channel_id FROM public.giveaways WHERE message_id = $1 AND guild_id = $2",
            msg_id,
            ctx.guild.id,
        )
        if not gw:
            return await ctx.error(await ctx.tr("config.giveaway.not_found"))

        flag = flag.lower()
        valid = {
            "role": "req_role_id",
            "bonus": "req_bonus_role_id",
            "ignore": "req_ignore_role_id",
            "messages": "req_messages",
            "level": "req_level",
        }

        if flag not in valid:
            return await ctx.error(await ctx.tr("config.giveaway.invalid_flag"))

        col = valid[flag]
        if flag == "bonus":
            try:
                roles = await RoleListConverter().convert(ctx, input)
                val = [r.id for r in roles]
                multipliers = [2] * len(val)
            except commands.BadArgument as e:
                return await ctx.error(str(e))
            except Exception:
                return await ctx.error(await ctx.tr("config.giveaway.role_unresolved", input=input))
            await self.bot.db.execute(
                "UPDATE public.giveaways SET req_bonus_role_id = $1, bonus_role_ids = $2, bonus_role_multipliers = $3 WHERE message_id = $4",
                val[0] if val else None,
                val,
                multipliers,
                msg_id,
            )
        elif flag in ["role", "ignore"]:
            try:
                role = await commands.RoleConverter().convert(ctx, input)
                val = role.id
            except commands.BadArgument:
                return await ctx.error(await ctx.tr("config.giveaway.role_unresolved", input=input))
            await self.bot.db.execute(
                f"UPDATE public.giveaways SET {col} = $1 WHERE message_id = $2", val, msg_id
            )
        else:
            try:
                val = int(input)
            except ValueError:
                return await ctx.error(
                    await ctx.tr("config.giveaway.invalid_number", input=input, flag=flag)
                )
            await self.bot.db.execute(
                f"UPDATE public.giveaways SET {col} = $1 WHERE message_id = $2", val, msg_id
            )

        await self.bot.redis.delete(f"giveaway:{msg_id}:data")
        await self._sync_req_embed(ctx, gw["channel_id"], msg_id, flag, val)
        await ctx.approve(
            await ctx.tr("config.giveaway.requirement_updated", flag=flag, input=input)
        )

    @giveaway_requirements.command(
        name="edit",
        description="Edit an existing requirement in the giveaway",
    )
    @FakePerms("manage_guild")
    async def giveaway_requirements_edit(
        self,
        ctx: Context,
        message: discord.Message,
        flag: str,
        *,
        input: str,
    ):
        await self.giveaway_requirements_add(ctx, message=message, flag=flag, input=input)

    @giveaway_requirements.command(
        name="remove",
        description="Remove a requirement from the giveaway",
    )
    @FakePerms("manage_guild")
    async def giveaway_requirements_remove(
        self,
        ctx: Context,
        message: discord.Message,
        flag: str,
    ):
        msg_id = message.id
        gw = await self.bot.db.fetchrow(
            "SELECT ended, channel_id FROM public.giveaways WHERE message_id = $1 AND guild_id = $2",
            msg_id,
            ctx.guild.id,
        )
        if not gw:
            return await ctx.error(await ctx.tr("config.giveaway.not_found"))

        flag = flag.lower()
        valid = {
            "role": "req_role_id",
            "bonus": "req_bonus_role_id",
            "ignore": "req_ignore_role_id",
            "messages": "req_messages",
            "level": "req_level",
        }

        if flag not in valid:
            return await ctx.error(await ctx.tr("config.giveaway.invalid_flag"))

        if flag == "bonus":
            await self.bot.db.execute(
                "UPDATE public.giveaways SET req_bonus_role_id = NULL, bonus_role_ids = NULL, bonus_role_multipliers = NULL WHERE message_id = $1",
                msg_id,
            )
        else:
            await self.bot.db.execute(
                f"UPDATE public.giveaways SET {valid[flag]} = NULL WHERE message_id = $1", msg_id
            )

        await self.bot.redis.delete(f"giveaway:{msg_id}:data")
        await self._sync_req_embed(ctx, gw["channel_id"], msg_id, flag, None)
        await ctx.approve(await ctx.tr("config.giveaway.requirement_removed", flag=flag))
