# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *  # noqa: F401,F403
from cogs.setup.models import AutoresponderFlags
from bot.slug.compat import (
    get_guild_tier,
    get_limit,
    TIER_NAMES,
)
from cogs.setup.autoresponders import invalidate_cache


class AutoresponderMixin(MixinMeta):
    @hybrid_group(
        name="autoresponder",
        aliases=["ar"],
        description="configure autoresponders for the server.",
    )
    async def autoresponder(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @autoresponder.command(
        name="add",
        description="add a new autoresponder trigger and response.",
        brief="hello, Hi there! --reply --self_destruct 10",
    )
    @FakePerms("manage_guild")
    async def autoresponder_add(self, ctx: Context, *, args: str):
        if "," not in args:
            return await ctx.error(await ctx.tr("config.autoresponder.args_invalid"))

        parts = args.split(",", 1)
        trigger = parts[0].strip()
        remaining = parts[1].strip()

        strict = True
        delete_after = None
        reply = False
        dm = False

        flags = re.findall(r"--\w+(?: \d+)?", remaining)
        response = re.sub(r"--\w+(?: \d+)?", "", remaining).strip()

        for flag in flags:
            if flag.startswith("--not_strict"):
                strict = False
            elif flag.startswith("--self_destruct"):
                match = re.match(r"--self_destruct (\d+)", flag)
                if match:
                    delete_after = int(match.group(1))
                else:
                    return await ctx.error(
                        await ctx.tr("config.autoresponder.self_destruct_invalid")
                    )
            elif flag.startswith("--reply"):
                reply = True
            elif flag.startswith("--dm"):
                dm = True

        if not response:
            return await ctx.error(await ctx.tr("config.autoresponder.args_invalid"))

        if "{embed}" in response or "{container}" in response:
            try:
                from bot.slug.parser.TagScript.converters.converter import EmbedConverter

                converter = EmbedConverter()
                test_response = await converter.convert(ctx, response)
                if test_response.view:
                    for child in test_response.view.children:
                        is_link = (
                            isinstance(child, discord.ui.Button)
                            and child.style == discord.ButtonStyle.link
                        )
                        if not is_link:
                            return await ctx.error(
                                await ctx.tr("config.autoresponder.link_buttons_only")
                            )
            except Exception as e:
                return await ctx.error(
                    await ctx.tr("config.autoresponder.invalid_embed", error=str(e))
                )

        limit = await get_limit(ctx.bot, ctx, "autoresponder")
        if limit is not None:
            count = (
                await ctx.bot.db.fetchval(
                    "SELECT COUNT(*) FROM public.autoresponders WHERE guild_id = $1",
                    ctx.guild.id,
                )
                or 0
            )
            if count >= limit:
                tier_id = await get_guild_tier(
                    ctx.bot,
                    ctx.guild.id if ctx.guild else None,
                )
                tier_label = TIER_NAMES.get(tier_id, "Free")
                return await ctx.error(
                    await ctx.tr("config.autoresponder.limit_reached", tier=tier_label, limit=limit)
                )

        exists = await ctx.bot.db.fetchval(
            "SELECT 1 FROM public.autoresponders WHERE guild_id = $1 AND trigger = $2",
            ctx.guild.id,
            trigger,
        )
        if exists:
            return await ctx.error(
                await ctx.tr("config.autoresponder.already_exists", trigger=trigger)
            )

        await ctx.bot.db.execute(
            """INSERT INTO public.autoresponders
            (guild_id, trigger, response, strict, delete_after, reply, dm)
            VALUES ($1, $2, $3, $4, $5, $6, $7)""",
            ctx.guild.id,
            trigger,
            response,
            strict,
            delete_after,
            reply,
            dm,
        )
        invalidate_cache(ctx.guild.id)

        resp_type_key = (
            "config.autoresponder.resp_type_embed"
            if ("{embed}" in response or "{container}" in response)
            else "config.autoresponder.resp_type_text"
        )
        resp_type = await ctx.tr(resp_type_key)
        msg = await ctx.tr("config.autoresponder.created", trigger=trigger, resp_type=resp_type)
        flag_labels = []
        if strict:
            flag_labels.append(await ctx.tr("config.autoresponder.flag_strict"))
        if reply:
            flag_labels.append(await ctx.tr("config.autoresponder.flag_reply"))
        if dm:
            flag_labels.append(await ctx.tr("config.autoresponder.flag_dm"))
        if delete_after:
            flag_labels.append(
                await ctx.tr("config.autoresponder.flag_self_destruct", seconds=delete_after)
            )
        if flag_labels:
            flags_header = await ctx.tr("config.autoresponder.flags_enabled")
            msg += "\n" + flags_header + "\n" + "\n".join(f"> {f}" for f in flag_labels)
        await ctx.approve(msg)

    autoresponder_add.flags_cls = AutoresponderFlags
    autoresponder_add.callback.flags_cls = AutoresponderFlags

    @autoresponder.command(
        name="remove",
        description="remove an autoresponder by its trigger.",
        brief="hello",
    )
    @FakePerms("manage_guild")
    async def autoresponder_remove(self, ctx: Context, *, trigger: str):
        result = await ctx.bot.db.execute(
            "DELETE FROM public.autoresponders WHERE guild_id = $1 AND trigger = $2",
            ctx.guild.id,
            trigger,
        )
        if result == "DELETE 0":
            return await ctx.error(await ctx.tr("config.autoresponder.not_found", trigger=trigger))

        await ctx.bot.db.execute(
            "DELETE FROM public.autoresponder_permissions WHERE guild_id = $1 AND trigger = $2",
            ctx.guild.id,
            trigger,
        )
        invalidate_cache(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.autoresponder.removed", trigger=trigger))

    @autoresponder.command(
        name="update",
        description="update an existing autoresponder's response.",
        brief="hello, Hey there! --reply",
    )
    @FakePerms("manage_guild")
    async def autoresponder_update(self, ctx: Context, *, args: str):
        if "," not in args:
            return await ctx.error(await ctx.tr("config.autoresponder.args_invalid"))

        parts = args.split(",", 1)
        trigger = parts[0].strip()
        remaining = parts[1].strip()

        exists = await ctx.bot.db.fetchval(
            "SELECT 1 FROM public.autoresponders WHERE guild_id = $1 AND trigger = $2",
            ctx.guild.id,
            trigger,
        )
        if not exists:
            return await ctx.error(await ctx.tr("config.autoresponder.not_found", trigger=trigger))

        strict = True
        delete_after = None
        reply = False
        dm = False

        flags = re.findall(r"--\w+(?: \d+)?", remaining)
        response = re.sub(r"--\w+(?: \d+)?", "", remaining).strip()

        for flag in flags:
            if flag.startswith("--not_strict"):
                strict = False
            elif flag.startswith("--self_destruct"):
                match = re.match(r"--self_destruct (\d+)", flag)
                if match:
                    delete_after = int(match.group(1))
                else:
                    return await ctx.error(
                        await ctx.tr("config.autoresponder.self_destruct_invalid")
                    )
            elif flag.startswith("--reply"):
                reply = True
            elif flag.startswith("--dm"):
                dm = True

        if not response:
            return await ctx.error(await ctx.tr("config.autoresponder.args_invalid"))

        if "{embed}" in response or "{container}" in response:
            try:
                from bot.slug.parser.TagScript.converters.converter import EmbedConverter

                converter = EmbedConverter()
                test_response = await converter.convert(ctx, response)
                if test_response.view:
                    for child in test_response.view.children:
                        is_link = (
                            isinstance(child, discord.ui.Button)
                            and child.style == discord.ButtonStyle.link
                        )
                        if not is_link:
                            return await ctx.error(
                                await ctx.tr("config.autoresponder.link_buttons_only")
                            )
            except Exception as e:
                return await ctx.error(
                    await ctx.tr("config.autoresponder.invalid_embed", error=str(e))
                )

        await ctx.bot.db.execute(
            """UPDATE public.autoresponders SET response = $3, strict = $4, delete_after = $5, reply = $6, dm = $7 WHERE guild_id = $1 AND trigger = $2""",
            ctx.guild.id,
            trigger,
            response,
            strict,
            delete_after,
            reply,
            dm,
        )
        invalidate_cache(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.autoresponder.updated", trigger=trigger))

    autoresponder_update.flags_cls = AutoresponderFlags
    autoresponder_update.callback.flags_cls = AutoresponderFlags

    @autoresponder.command(
        name="list",
        description="list all autoresponders for this server.",
    )
    @FakePerms("manage_guild")
    async def autoresponder_list(self, ctx: Context):
        rows = await ctx.bot.db.fetch(
            "SELECT trigger, response, strict, delete_after, reply, dm FROM public.autoresponders WHERE guild_id = $1 ORDER BY created_at",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.autoresponder.list_empty"))

        strict_label = await ctx.tr("config.autoresponder.label_strict")
        not_strict_label = await ctx.tr("config.autoresponder.label_not_strict")
        reply_label = await ctx.tr("config.autoresponder.label_reply")
        dm_label = await ctx.tr("config.autoresponder.label_dm")

        entries = []
        for row in rows:
            flags_parts = []
            if row["strict"]:
                flags_parts.append(strict_label)
            else:
                flags_parts.append(not_strict_label)
            if row["reply"]:
                flags_parts.append(reply_label)
            if row["dm"]:
                flags_parts.append(dm_label)
            if row["delete_after"]:
                sd_text = await ctx.tr(
                    "config.autoresponder.label_self_destruct", seconds=row["delete_after"]
                )
                flags_parts.append(sd_text)

            resp_preview = row["response"][:50] + ("..." if len(row["response"]) > 50 else "")
            entries.append(f"**{row['trigger']}** → `{resp_preview}`\n-# {', '.join(flags_parts)}")

        title = await ctx.tr("config.autoresponder.list_title")
        footer = await ctx.tr("config.autoresponder.list_footer", count=len(rows))

        embeds = []
        for chunk in discord.utils.as_chunks(entries, 5):
            embed = discord.Embed(
                title=title,
                description="\n\n".join(chunk),
                color=COLORS.NEUTRAL,
            )
            if ctx.guild.icon:
                embed.set_footer(text=footer, icon_url=ctx.guild.icon.url)
            else:
                embed.set_footer(text=footer)
            embeds.append(embed)

        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()

    @autoresponder.command(
        name="clear",
        description="clear all autoresponders for this server.",
    )
    @FakePerms("manage_guild")
    async def autoresponder_clear(self, ctx: Context):
        count = (
            await ctx.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.autoresponders WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )

        if count == 0:
            return await ctx.error(await ctx.tr("config.autoresponder.clear_empty"))

        title = await ctx.tr("config.autoresponder.clear_title")
        desc = await ctx.tr("config.autoresponder.clear_confirm")
        confirm = await ctx.prompt(
            title=title,
            description=desc,
            user=ctx.author,
        )
        if not confirm:
            return await ctx.neutral(await ctx.tr("config.autoresponder.clear_cancelled"))

        await ctx.bot.db.execute(
            "DELETE FROM public.autoresponders WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.bot.db.execute(
            "DELETE FROM public.autoresponder_permissions WHERE guild_id = $1",
            ctx.guild.id,
        )
        invalidate_cache(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.autoresponder.cleared", count=count))

    @autoresponder.command(
        name="allow",
        description="allow a user, role, or channel for a trigger.",
        brief="hello, @User",
    )
    @FakePerms("manage_guild")
    async def autoresponder_allow(self, ctx: Context, *, args: str):
        if "," not in args:
            return await ctx.error(await ctx.tr("config.autoresponder.args_invalid"))

        parts = args.split(",", 1)
        trigger = parts[0].strip()
        target_str = parts[1].strip()

        exists = await ctx.bot.db.fetchval(
            "SELECT 1 FROM public.autoresponders WHERE guild_id = $1 AND trigger = $2",
            ctx.guild.id,
            trigger,
        )
        if not exists:
            return await ctx.error(await ctx.tr("config.autoresponder.not_found", trigger=trigger))

        target, target_type = await resolve_target(ctx, target_str)
        if target is None:
            return await ctx.error(await ctx.tr("config.autoresponder.invalid_target"))

        await ctx.bot.db.execute(
            """INSERT INTO public.autoresponder_permissions
            (guild_id, trigger, target_id, target_type, permission_type)
            VALUES ($1, $2, $3, $4, 'allow')
            ON CONFLICT (guild_id, trigger, target_id)
            DO UPDATE SET permission_type = 'allow'""",
            ctx.guild.id,
            trigger,
            target.id,
            target_type,
        )
        await ctx.approve(
            await ctx.tr(
                "config.autoresponder.allow_added",
                target_type=target_type,
                target=target.mention,
                trigger=trigger,
            )
        )

    @autoresponder.command(
        name="deny",
        description="deny a user, role, or channel for a trigger.",
        brief="hello, @User",
    )
    @FakePerms("manage_guild")
    async def autoresponder_deny(self, ctx: Context, *, args: str):
        if "," not in args:
            return await ctx.error(await ctx.tr("config.autoresponder.args_invalid"))

        parts = args.split(",", 1)
        trigger = parts[0].strip()
        target_str = parts[1].strip()

        exists = await ctx.bot.db.fetchval(
            "SELECT 1 FROM public.autoresponders WHERE guild_id = $1 AND trigger = $2",
            ctx.guild.id,
            trigger,
        )
        if not exists:
            return await ctx.error(await ctx.tr("config.autoresponder.not_found", trigger=trigger))

        target, target_type = await resolve_target(ctx, target_str)
        if target is None:
            return await ctx.error(await ctx.tr("config.autoresponder.invalid_target"))

        await ctx.bot.db.execute(
            """INSERT INTO public.autoresponder_permissions
            (guild_id, trigger, target_id, target_type, permission_type)
            VALUES ($1, $2, $3, $4, 'deny')
            ON CONFLICT (guild_id, trigger, target_id)
            DO UPDATE SET permission_type = 'deny'""",
            ctx.guild.id,
            trigger,
            target.id,
            target_type,
        )
        await ctx.approve(
            await ctx.tr(
                "config.autoresponder.deny_added",
                target_type=target_type,
                target=target.mention,
                trigger=trigger,
            )
        )

    @autoresponder.command(
        name="permissions",
        description="view allow/deny permissions for a trigger.",
        brief="hello",
        aliases=["perms"],
    )
    @FakePerms("manage_guild")
    async def autoresponder_permissions(self, ctx: Context, *, trigger: str):
        exists = await ctx.bot.db.fetchval(
            "SELECT 1 FROM public.autoresponders WHERE guild_id = $1 AND trigger = $2",
            ctx.guild.id,
            trigger,
        )
        if not exists:
            return await ctx.error(await ctx.tr("config.autoresponder.not_found", trigger=trigger))

        perms = await ctx.bot.db.fetch(
            "SELECT target_id, target_type, permission_type FROM public.autoresponder_permissions WHERE guild_id = $1 AND trigger = $2",
            ctx.guild.id,
            trigger,
        )
        if not perms:
            return await ctx.neutral(
                await ctx.tr("config.autoresponder.perms_none", trigger=trigger)
            )

        allowed_label = await ctx.tr("config.autoresponder.label_allowed")
        denied_label = await ctx.tr("config.autoresponder.label_denied")

        allowed = []
        denied = []
        for row in perms:
            tid, ttype, ptype = row["target_id"], row["target_type"], row["permission_type"]
            if ttype == "user":
                mention = f"<@{tid}>"
            elif ttype == "role":
                mention = f"<@&{tid}>"
            else:
                mention = f"<#{tid}>"
            (allowed if ptype == "allow" else denied).append(f"{mention} ({ttype})")

        desc_parts = []
        if allowed:
            desc_parts.append(f"**{allowed_label}**\n" + "\n".join(f"- {a}" for a in allowed))
        if denied:
            desc_parts.append(f"**{denied_label}**\n" + "\n".join(f"- {d}" for d in denied))

        title = await ctx.tr("config.autoresponder.perms_title", trigger=trigger)
        embed = discord.Embed(
            title=title,
            description="\n\n".join(desc_parts),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)
