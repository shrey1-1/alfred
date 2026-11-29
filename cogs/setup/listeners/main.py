# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import re
from contextlib import suppress
from datetime import datetime, timedelta, timezone

from discord.ext import tasks

from bot.slug.compat import log
from cogs.setup.modules._header import *


def _emoji_str(emoji: discord.PartialEmoji | str) -> str:
    return str(emoji)


def _timer_embed(
    row,
) -> "discord.Embed | None":
    if not row["use_embed"]:
        return None
    fields = (
        row["embed_title"],
        row["embed_description"],
        row["embed_author"],
        row["embed_footer"],
        row["embed_thumbnail"],
        row["embed_image"],
    )
    if not any(fields):
        return None
    color = row["embed_color"] if row["embed_color"] is not None else 0x5865F2
    em = discord.Embed(
        title=row["embed_title"] or None, description=row["embed_description"] or None, color=color
    )
    if row["embed_author"]:
        em.set_author(name=row["embed_author"], icon_url=row["embed_author_icon"] or None)
    if row["embed_footer"]:
        em.set_footer(text=row["embed_footer"], icon_url=row["embed_footer_icon"] or None)
    if row["embed_thumbnail"]:
        em.set_thumbnail(url=row["embed_thumbnail"])
    if row["embed_image"]:
        em.set_image(url=row["embed_image"])
    return em


async def _timer_send(
    bot,
    channel,
    row,
):
    template = row.get("embed_template") or ""
    message_content = row["message"] or ""

    guild = channel.guild if hasattr(channel, "guild") else None
    bot_member = guild.me if guild else None

    if bot_member:
        from bot.slug.parser.TagScript.executor import ActionExecutor

        class _FakeMsg:
            def __init__(self, author, channel, guild):
                self.author = author
                self.channel = channel
                self.guild = guild

        fake_ctx = _FakeMsg(bot_member, channel, guild)

        if template:
            template = ActionExecutor._replace_placeholders(template, fake_ctx)
        if message_content:
            message_content = ActionExecutor._replace_placeholders(message_content, fake_ctx)

    if template and ("{embed}" in template or "{container" in template or "{content" in template):
        parser = EmbedParser()
        parsed = parser.parse(template)
        if parsed.embeds or parsed.content:
            return await channel.send(
                content=parsed.content,
                embeds=parsed.embeds or None,
                view=parsed.layout_view or parsed.view,
            )
    embed = _timer_embed(row)
    content = message_content or None
    if not embed and not content:
        return None
    parser = EmbedParser()
    response = parser.parse(content or "") if content else None
    if response and response.embeds:
        return await channel.send(content=response.content, embeds=response.embeds)
    payload = {"content": (response.content if response else content) or content}
    if embed:
        payload["embed"] = embed
    return await channel.send(**{k: v for k, v in payload.items() if v is not None})


def _autoreact_match(
    row,
    content: str,
) -> bool:
    trigger = row["trigger"]
    mode = row["match_mode"]
    cs = bool(row["case_sensitive"])
    if not cs:
        haystack, needle = content.lower(), trigger.lower()
    else:
        haystack, needle = content, trigger
    if mode == "exact":
        return haystack.strip() == needle
    if mode == "contains":
        return needle in haystack
    if mode == "startswith":
        return haystack.startswith(needle)
    if mode == "endswith":
        return haystack.endswith(needle)
    if mode == "regex":
        try:
            flags = 0 if cs else re.IGNORECASE
            return bool(re.search(trigger, content, flags))
        except re.error:
            return False
    return False


class ListenersMixin(MixinMeta):
    @Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.guild:
            return
        try:
            await self._handle_ticket_activity(message)
        except Exception as exc:
            log.exception("[cfg] ticket-activity failed: %s", exc)
        try:
            await self._handle_autoreact(message)
        except Exception as exc:
            log.exception("[cfg] autoreact failed: %s", exc)
        try:
            await self._handle_bind(message)
        except Exception as exc:
            log.exception("[cfg] bind failed: %s", exc)
        try:
            await self._handle_alias(message)
        except Exception as exc:
            log.exception("[cfg] alias failed: %s", exc)

    @Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        try:
            await self._handle_autorole(member)
        except Exception:
            pass

    @Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        if not payload.guild_id:
            return
        if payload.member and payload.member.bot:
            return
        emoji = _emoji_str(payload.emoji)
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM public.reaction_roles WHERE guild_id = $1 AND message_id = $2 AND emoji = $3",
            payload.guild_id,
            payload.message_id,
            emoji,
        )
        if not row:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return
        member = payload.member or guild.get_member(payload.user_id)
        if not member or member.bot:
            return
        role = guild.get_role(row["role_id"])
        if not role or role.permissions.administrator:
            return
        try:
            await member.add_roles(role, reason="Reaction Role")
        except discord.HTTPException:
            pass

    @Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        if not payload.guild_id:
            return
        emoji = _emoji_str(payload.emoji)
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM public.reaction_roles WHERE guild_id = $1 AND message_id = $2 AND emoji = $3",
            payload.guild_id,
            payload.message_id,
            emoji,
        )
        if not row:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return
        member = guild.get_member(payload.user_id)
        if not member or member.bot:
            return
        role = guild.get_role(row["role_id"])
        if not role:
            return
        try:
            await member.remove_roles(role, reason="Reaction Role")
        except discord.HTTPException:
            pass

    _BIND_NAMES_CACHE: dict[int, tuple[float, set[str]]] = {}
    _BIND_NAMES_TTL = 60.0

    async def _bind_names(self, guild_id: int) -> set[str]:
        import time as _time

        now = _time.monotonic()
        hit = self._BIND_NAMES_CACHE.get(guild_id)
        if hit and (now - hit[0]) < self._BIND_NAMES_TTL:
            return hit[1]
        try:
            rows = await self.bot.db.fetch(
                "SELECT DISTINCT name FROM public.binds WHERE guild_id = $1",
                guild_id,
            )
            names = {str(r["name"]) for r in rows}
        except Exception:
            names = hit[1] if hit else set()
        self._BIND_NAMES_CACHE[guild_id] = (now, names)
        return names

    async def _resolve_bind_target(
        self,
        guild: discord.Guild,
        token: str,
    ) -> "discord.Member | None":
        token = (token or "").strip()
        if not token:
            return None
        if token.isdigit():
            member = guild.get_member(int(token))
            if member is not None:
                return member
            try:
                return await guild.fetch_member(int(token))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return None
        lowered = token.lower().lstrip("@")
        member = discord.utils.find(
            lambda m: m.name.lower() == lowered or m.display_name.lower() == lowered,
            guild.members,
        )
        if member is not None:
            return member
        try:
            found = await guild.query_members(lowered, limit=5)
        except (discord.HTTPException, discord.Forbidden):
            return None
        for m in found or []:
            if m.name.lower() == lowered or m.display_name.lower() == lowered:
                return m
        return None

    async def _handle_bind(self, message: discord.Message) -> None:
        if not message.content:
            return
        token: str | None = None
        if message.mentions or message.reference:
            text = re.sub(r"<@!?\d+>", "", message.content).strip()
            name = " ".join(text.split()).lower()
            row = await self.bot.db.fetchrow(
                "SELECT role_id, category FROM public.binds WHERE guild_id = $1 AND name = $2 LIMIT 1",
                message.guild.id,
                name,
            )
        else:
            parts = " ".join(message.content.split()).lower().split(None, 1)
            if len(parts) < 2:
                return
            if parts[0] not in await self._bind_names(message.guild.id):
                return
            token = parts[1]
            name = parts[0]
            row = await self.bot.db.fetchrow(
                "SELECT role_id, category FROM public.binds WHERE guild_id = $1 AND name = $2 LIMIT 1",
                message.guild.id,
                parts[0],
            )
        if not row:
            return
        manager_row = await self.bot.db.fetchrow(
            "SELECT role_id FROM public.bind_managers WHERE guild_id = $1",
            message.guild.id,
        )
        manager_role = message.guild.get_role(manager_row["role_id"]) if manager_row else None
        category_manager_role = None
        if row["category"]:
            cat_manager_row = await self.bot.db.fetchrow(
                "SELECT role_id FROM public.bind_category_managers WHERE guild_id = $1 AND category = $2",
                message.guild.id,
                row["category"],
            )
            if cat_manager_row:
                category_manager_role = message.guild.get_role(cat_manager_row["role_id"])
        author = message.author
        if not isinstance(author, discord.Member):
            return
        has_perm = (
            (manager_role and manager_role in author.roles)
            or (category_manager_role and category_manager_role in author.roles)
            or author.guild_permissions.administrator
        )
        if not has_perm:
            return
        target: Optional[discord.Member] = None
        if message.reference and message.reference.message_id:
            try:
                ref = await message.channel.fetch_message(message.reference.message_id)
                if not ref.author.bot and ref.author != author:
                    target = message.guild.get_member(ref.author.id)
                    if target is None:
                        with suppress(Exception):
                            target = await message.guild.fetch_member(ref.author.id)
            except discord.NotFound:
                return
        elif message.mentions:
            target = message.guild.get_member(message.mentions[0].id)
            if target is None:
                with suppress(Exception):
                    target = await message.guild.fetch_member(message.mentions[0].id)
        elif token is not None:
            target = await self._resolve_bind_target(message.guild, token)
        if not target or target.bot:
            return
        role = message.guild.get_role(row["role_id"])
        if not role or role.permissions.administrator:
            return
        try:
            if role in target.roles:
                embed = discord.Embed(
                    description=f"{message.author.mention}: Removed role **@{role.name}** from {target.mention}.",
                    color=COLORS.NEUTRAL,
                )
                await message.channel.send(embed=embed)
                await target.remove_roles(role, reason=f"Bind remove by {author}")
                await self._log_bind(message.guild, author, target, role, name, given=False)
            else:
                embed = discord.Embed(
                    description=f"{message.author.mention}: Added role **@{role.name}** to {target.mention}.",
                    color=COLORS.NEUTRAL,
                )
                await message.channel.send(embed=embed)
                await target.add_roles(role, reason=f"Bind add by {author}")
                await self._log_bind(message.guild, author, target, role, name, given=True)
        except discord.HTTPException:
            pass

    async def _log_bind(
        self,
        guild: discord.Guild,
        actor: discord.Member,
        target: discord.Member,
        role: discord.Role,
        keyword: str,
        *,
        given: bool,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT channel_id FROM public.bind_logs WHERE guild_id = $1", guild.id
        )
        if not row:
            return

        channel = guild.get_channel(row["channel_id"])
        if not isinstance(channel, discord.TextChannel):
            return

        embed = discord.Embed(
            title="Role Given" if given else "Role Removed",
            color=COLORS.APPROVE if given else COLORS.WARN,
            timestamp=discord.utils.utcnow(),
        )
        embed.description = (
            f"**Actor:** {actor.mention} (`{actor.id}`)\n"
            f"**Target:** {target.mention} (`{target.id}`)\n"
            f"**Role:** {role.mention}\n"
            f"**Keyword:** `{keyword}`"
        )
        embed.set_author(name=str(actor), icon_url=actor.display_avatar.url)

        with suppress(discord.HTTPException):
            await channel.send(embed=embed)

    async def _handle_ticket_activity(self, message: discord.Message) -> None:
        if await is_ticket_channel(self.bot, message.channel.id):
            await self.bot.db.execute(
                "UPDATE tickets.open SET last_message_at = NOW() WHERE channel_id = $1 AND status = 'open'",
                message.channel.id,
            )

    async def _handle_autoreact(
        self,
        message: discord.Message,
    ) -> None:
        if await self.bot.ratelimiter.is_rate_limited(
            f"autoreact:user:{message.guild.id}:{message.author.id}",
            limit=1,
            window=1,
        ):
            return
        if await self.bot.ratelimiter.is_rate_limited(
            f"autoreact:guild:{message.guild.id}",
            limit=60,
            window=60,
        ):
            return

        reactions: list[str] = []
        seen: set[str] = set()

        def _add(
            iterable,
        ) -> None:
            for r in iterable or []:
                if r and r not in seen:
                    seen.add(r)
                    reactions.append(r)

        rows = await self.bot.db.fetch(
            """SELECT id, trigger, reactions, match_mode, case_sensitive, cooldown_seconds,
                       allowed_channels, ignored_channels, allowed_roles, ignored_roles
                FROM public.autoreact WHERE guild_id = $1 AND enabled = TRUE""",
            message.guild.id,
        )

        if rows and message.content:
            cid = message.channel.id
            role_ids = {r.id for r in getattr(message.author, "roles", [])}
            now = datetime.now(timezone.utc)
            for row in rows:
                if not _autoreact_match(row, message.content):
                    continue
                allowed_ch = list(row["allowed_channels"] or [])
                ignored_ch = list(row["ignored_channels"] or [])
                if allowed_ch and cid not in allowed_ch:
                    continue
                if cid in ignored_ch:
                    continue
                allowed_r = list(row["allowed_roles"] or [])
                ignored_r = list(row["ignored_roles"] or [])
                if allowed_r and not role_ids.intersection(allowed_r):
                    continue
                if ignored_r and role_ids.intersection(ignored_r):
                    continue
                cd = int(row["cooldown_seconds"] or 0)
                if cd > 0:
                    last = await self.bot.db.fetchval(
                        "SELECT last_fired FROM public.autoreact_cooldowns WHERE guild_id = $1 AND ar_id = $2 AND user_id = $3",
                        message.guild.id,
                        row["id"],
                        message.author.id,
                    )
                    if last and (now - last) < timedelta(seconds=cd):
                        continue
                    await self.bot.db.execute(
                        """INSERT INTO public.autoreact_cooldowns (guild_id, ar_id, user_id, last_fired)
                           VALUES ($1, $2, $3, $4)
                           ON CONFLICT (guild_id, ar_id, user_id) DO UPDATE SET last_fired = EXCLUDED.last_fired""",
                        message.guild.id,
                        row["id"],
                        message.author.id,
                        now,
                    )
                _add(row["reactions"])
                if len(reactions) >= 10:
                    break

        if len(reactions) < 10:
            ch_row = await self.bot.db.fetchrow(
                "SELECT reactions FROM public.autoreact_channels WHERE guild_id = $1 AND channel_id = $2",
                message.guild.id,
                message.channel.id,
            )
            if ch_row:
                _add(ch_row["reactions"])

        if (
            len(reactions) < 10
            and isinstance(message.author, discord.Member)
            and message.author.roles
        ):
            role_ids_list = [r.id for r in message.author.roles]
            role_rows = await self.bot.db.fetch(
                "SELECT reactions FROM public.autoreact_roles WHERE guild_id = $1 AND role_id = ANY($2::bigint[])",
                message.guild.id,
                role_ids_list,
            )
            for row in role_rows:
                _add(row["reactions"])
                if len(reactions) >= 10:
                    break

        if len(reactions) < 10:
            user_row = await self.bot.db.fetchrow(
                "SELECT reactions FROM public.autoreact_users WHERE guild_id = $1 AND user_id = $2",
                message.guild.id,
                message.author.id,
            )
            if user_row:
                _add(user_row["reactions"])

        if not reactions:
            return

        for emoji in reactions[:10]:
            try:
                await message.add_reaction(emoji)
            except discord.RateLimited:
                return
            except (discord.HTTPException, discord.NotFound, discord.Forbidden):
                pass

    async def _handle_autorole(self, member: discord.Member) -> None:
        guild = member.guild
        member_type = "bots" if member.bot else "humans"

        rows = await self.bot.db.fetch(
            "SELECT role_id FROM public.autorole WHERE guild_id = $1 AND type = ANY($2::text[])",
            guild.id,
            ["all", member_type],
        )
        if not rows:
            return

        roles = [
            r
            for r in (guild.get_role(row["role_id"]) for row in rows)
            if r is not None and r.is_assignable() and not r.permissions.administrator
        ]
        if not roles:
            return

        if not hasattr(self, "_autorole_queues"):
            self._autorole_queues: dict[int, asyncio.Queue] = {}

        if guild.id not in self._autorole_queues:
            self._autorole_queues[guild.id] = asyncio.Queue()
            asyncio.create_task(self._autorole_worker(guild.id))

        await self._autorole_queues[guild.id].put((member, roles))

    @Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        if before.premium_since == after.premium_since:
            return
        try:
            if not before.premium_since and after.premium_since:
                await self._handle_boost_start(after)
            elif before.premium_since and not after.premium_since:
                await self._handle_boost_end(after)
        except Exception:
            pass

    async def _handle_boost_start(self, member: discord.Member) -> None:
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM boosterrole.award_roles WHERE guild_id = $1",
            member.guild.id,
        )
        if not rows:
            return
        roles = [
            r
            for r in (member.guild.get_role(row["role_id"]) for row in rows)
            if r is not None and r.is_assignable() and not r.permissions.administrator
        ]
        if roles:
            try:
                await member.add_roles(*roles, reason="Booster award roles")
            except discord.HTTPException:
                pass

    async def _handle_boost_end(self, member: discord.Member) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM boosterrole.roles WHERE guild_id = $1 AND user_id = $2",
            member.guild.id,
            member.id,
        )
        if row:
            role = member.guild.get_role(row["role_id"])
            if role:
                try:
                    await role.delete(reason="Member stopped boosting")
                except discord.HTTPException:
                    pass
            await self.bot.db.execute(
                "DELETE FROM boosterrole.roles WHERE guild_id = $1 AND user_id = $2",
                member.guild.id,
                member.id,
            )
            await self.bot.db.execute(
                "DELETE FROM boosterrole.shared_members WHERE guild_id = $1 AND owner_id = $2",
                member.guild.id,
                member.id,
            )
            self.role_invalidate(member.guild.id, member.id)

    @tasks.loop(minutes=5)
    async def _boosterrole_sweep(self) -> None:
        rows = await self.bot.db.fetch("SELECT guild_id, user_id, role_id FROM boosterrole.roles")
        for row in rows:
            guild = self.bot.get_guild(row["guild_id"])
            if not guild:
                continue
            member = guild.get_member(row["user_id"])
            if member and member.premium_since:
                continue
            role = guild.get_role(row["role_id"])
            if role:
                try:
                    await role.delete(reason="Boosterrole sweep: member stopped boosting")
                except discord.HTTPException:
                    pass
            await self.bot.db.execute(
                "DELETE FROM boosterrole.roles WHERE guild_id = $1 AND user_id = $2",
                row["guild_id"],
                row["user_id"],
            )
            await self.bot.db.execute(
                "DELETE FROM boosterrole.shared_members WHERE guild_id = $1 AND owner_id = $2",
                row["guild_id"],
                row["user_id"],
            )
            self.role_invalidate(row["guild_id"], row["user_id"])
            await asyncio.sleep(0.3)

    @_boosterrole_sweep.before_loop
    async def _before_boosterrole_sweep(self) -> None:
        await self.bot.wait_until_ready()

    @tasks.loop(seconds=30)
    async def _timer_loop(
        self,
    ) -> None:
        try:
            from contextlib import suppress

            now = datetime.now(timezone.utc)
            rows = await self.bot.db.fetch(
                """SELECT id, guild_id, channel_id, interval, message, enabled, use_embed,
                           embed_title, embed_description, embed_color, embed_author, embed_author_icon,
                           embed_footer, embed_footer_icon, embed_thumbnail, embed_image, embed_template,
                           delete_previous, last_message_id, start_at, end_at, max_runs, run_count
                    FROM public.timers WHERE next_run <= $1 AND enabled = TRUE""",
                now,
            )
            for row in rows:
                if row["start_at"] and now < row["start_at"]:
                    continue
                if row["end_at"] and now > row["end_at"]:
                    await self.bot.db.execute(
                        "UPDATE public.timers SET enabled = FALSE WHERE id = $1",
                        row["id"],
                    )
                    continue
                run_count = int(row["run_count"] or 0)
                max_runs = row["max_runs"]
                if max_runs and run_count >= int(max_runs):
                    print(
                        f"[TIMER] Timer {row['id']} max_runs reached: {run_count}/{max_runs}, disabling"
                    )
                    await self.bot.db.execute(
                        "UPDATE public.timers SET enabled = FALSE WHERE id = $1",
                        row["id"],
                    )
                    continue
                channel = self.bot.get_channel(row["channel_id"])
                sent = None
                if isinstance(channel, discord.TextChannel):
                    try:
                        if row["delete_previous"] and row["last_message_id"]:
                            try:
                                prev = await channel.fetch_message(int(row["last_message_id"]))
                                await prev.delete()
                            except (discord.HTTPException, discord.NotFound):
                                pass
                        sent = await _timer_send(self.bot, channel, row)
                    except Exception as e:
                        import traceback

                        traceback.print_exc()
                await self.bot.db.execute(
                    """UPDATE public.timers
                       SET next_run = $1, run_count = run_count + 1, last_message_id = $3
                       WHERE id = $2""",
                    now + timedelta(seconds=row["interval"]),
                    row["id"],
                    sent.id if sent else row["last_message_id"],
                )
        except Exception as e:
            import traceback

            traceback.print_exc()

    @_timer_loop.before_loop
    async def _before_timer_loop(self) -> None:
        await self.bot.wait_until_ready()

    async def _handle_alias(self, message: discord.Message) -> None:
        ctx = await self.bot.get_context(message)
        if ctx.valid:
            return

        prefixes = await self.bot.get_prefix(message)
        if isinstance(prefixes, str):
            prefixes = [prefixes]

        used_prefix = next(
            (p for p in prefixes if message.content.startswith(p)),
            None,
        )
        if used_prefix is None:
            return

        after_prefix = message.content[len(used_prefix) :].strip()
        parts = after_prefix.split()
        if not parts:
            return

        row = None
        matched_len = 1
        for length in range(min(3, len(parts)), 0, -1):
            candidate = " ".join(parts[:length]).lower()
            found = await self.bot.db.fetchrow(
                "SELECT command FROM public.aliases WHERE guild_id = $1 AND alias = $2",
                message.guild.id,
                candidate,
            )
            if found:
                row = found
                matched_len = length
                break

        if not row:
            return

        command_template = row["command"]
        user_args = parts[matched_len:]

        def _substitute(match: re.Match) -> str:
            idx = int(match.group(1))
            return user_args[idx] if idx < len(user_args) else match.group(0)

        command_str = re.sub(r"\{(\d+)\}", _substitute, command_template)

        if "{" not in command_template and user_args:
            command_str = f"{command_str} {' '.join(user_args)}"

        message.content = f"{used_prefix}{command_str}"
        new_ctx = await self.bot.get_context(message)
        if new_ctx.valid:
            await self.bot.invoke(new_ctx)

    async def _autorole_worker(self, guild_id: int) -> None:
        queue = self._autorole_queues[guild_id]
        while True:
            try:
                member, roles = await asyncio.wait_for(queue.get(), timeout=60.0)
            except asyncio.TimeoutError:
                if queue.empty():
                    self._autorole_queues.pop(guild_id, None)
                    return
                continue
            try:
                await member.add_roles(*roles, reason="Auto role on join")
            except discord.HTTPException:
                pass
            finally:
                queue.task_done()
            await asyncio.sleep(0.5)
