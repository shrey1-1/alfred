# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import json
import re
import time
from typing import Any

import discord

from bot.slug.compat import log
from bot.slug.compat import DISCORD_USER_MENTION

_CC_CACHE: dict[int, tuple[float, dict[str, dict]]] = {}
_CC_TTL = 30.0

_FALLBACK_RE = re.compile(r"\{([a-zA-Z0-9_.+]+)\|([^{}]*)\}")

_EMBED_TAG_RE = re.compile(
    r"\{\s*(?:title|description|field|color|thumbnail|image|author|footer)\s*:",
    re.IGNORECASE,
)
_LEFTOVER_PLACEHOLDER_RE = re.compile(r"\{(?:punishment|role|case)\.[A-Za-z0-9_.]+\}")


def renders_embed(script: str) -> bool:
    """Whether the script produces an embed a failure can be reported in."""
    return bool(_EMBED_TAG_RE.search(script))


def neutralize_placeholders(script: str) -> str:
    """Replace placeholders that never got filled so no raw braces leak."""
    return _LEFTOVER_PLACEHOLDER_RE.sub("N/A", script)


def inject_failure_field(script: str, notices: list[str]) -> str:
    """Report action failures inside the embed the command renders."""
    text = " / ".join(n.strip() for n in notices if n and n.strip())
    if not text:
        return script
    return "{field: ⚠️ Error && " + text + " && false}" + script


def resolve_arg_fallbacks(
    script: str,
    extras: dict[str, str],
) -> str:
    def _sub(m: re.Match) -> str:
        key, fallback = m.group(1), m.group(2)
        if key not in extras:
            return m.group(0)
        value = extras[key]
        return str(value) if value not in (None, "") else fallback

    return _FALLBACK_RE.sub(_sub, script)


async def _load_commands(
    bot,
    guild_id: int,
) -> dict[str, dict]:
    now = time.monotonic()
    hit = _CC_CACHE.get(guild_id)
    if hit and (now - hit[0]) < _CC_TTL:
        return hit[1]
    rows = await bot.db.fetch(
        "SELECT * FROM customcommands.commands WHERE guild_id = $1 AND enabled = TRUE",
        guild_id,
    )
    data = {row["name"]: dict(row) for row in rows}
    _CC_CACHE[guild_id] = (now, data)
    return data


def invalidate_cache(
    guild_id: int,
) -> None:
    _CC_CACHE.pop(guild_id, None)


def _normalize_schema(
    schema: Any,
) -> list[dict]:
    if not schema:
        return []
    while isinstance(schema, str):
        try:
            schema = json.loads(schema)
        except Exception:
            return []
    if not isinstance(schema, list):
        return []
    return [item for item in schema if isinstance(item, dict)]


def tokenize_args(
    raw: str,
    schema: list[dict] | Any,
) -> tuple[dict[str, str], str | None]:
    values: dict[str, str] = {}
    remaining = raw.strip()
    for spec in _normalize_schema(schema):
        name = spec.get("name")
        kind = spec.get("kind", "optional")
        if kind == "rest":
            values[name] = remaining
            remaining = ""
            continue
        remaining = remaining.lstrip()
        if not remaining:
            if kind == "required":
                return values, name
            values[name] = ""
            continue
        parts = remaining.split(maxsplit=1)
        values[name] = parts[0]
        remaining = parts[1] if len(parts) > 1 else ""
    return values, None


async def resolve_target(
    guild: discord.Guild,
    raw: str,
) -> discord.Member | None:
    raw = (raw or "").strip()
    match = DISCORD_USER_MENTION.search(raw)
    if match:
        try:
            user_id = int(match.group(1))
        except (TypeError, ValueError):
            return None
    else:
        first = raw.split(maxsplit=1)[0] if raw else ""
        if not first.isdigit():
            return None
        user_id = int(first)
    member = guild.get_member(user_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(user_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return None


async def fetch_dm_target(
    bot,
    guild: discord.Guild,
    token: str,
) -> "discord.Member | discord.User | None":
    raw = (token or "").strip()
    match = DISCORD_USER_MENTION.match(raw)
    user_id = int(match.group(1)) if match else (int(raw) if raw.isdigit() else None)
    if user_id is None:
        return None
    try:
        return await guild.fetch_member(user_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        pass
    try:
        return bot.get_user(user_id) or await bot.fetch_user(user_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return None


def sanitize_input(value: str) -> str:
    if not value:
        return value
    return value.replace("{", chr(0x2774)).replace("}", chr(0x2775))


def build_arg_extras(
    raw: str,
    schema: list[dict] | Any,
    values: dict[str, str],
) -> dict[str, str]:
    values = {k: sanitize_input(v) for k, v in values.items()}
    raw = sanitize_input(raw)
    extras: dict[str, str] = dict(values)
    extras["arg"] = raw
    extras["args"] = raw
    extras["arg.raw"] = raw
    extras["args.raw"] = raw
    tokens = raw.split()
    extras["arg.count"] = str(len(tokens))
    extras["args.count"] = str(len(tokens))
    for i, tok in enumerate(tokens, start=1):
        extras[f"arg.{i}"] = tok
        extras[f"arg{i}"] = tok
        extras[f"args.{i}"] = tok
        extras[str(i)] = tok
        extras[f"arg.{i}+"] = " ".join(tokens[i - 1 :])
        extras[f"args.rest.{i}"] = " ".join(tokens[i - 1 :])
    for spec in _normalize_schema(schema):
        name = spec.get("name")
        if name in values:
            extras[f"arg.{name}"] = values[name]
    return extras


def identity_extras(ctx, target) -> dict[str, str]:
    author = ctx.author
    guild = ctx.guild
    channel = ctx.channel
    top_role = next((r for r in reversed(author.roles) if r.id != guild.id), None)

    raw = {
        "user": str(author),
        "user.name": author.name,
        "user.display_name": author.display_name,
        "user.top_role": top_role.name if top_role else "N/A",
        "user.role_text_list": ", ".join(r.name for r in reversed(author.roles) if r.id != guild.id)
        or "N/A",
        "moderator": author.mention,
        "moderator.name": author.name,
        "moderator.username": author.name,
        "moderator.display_name": author.display_name,
        "moderator.tag": str(author),
        "author": author.mention,
        "author.name": author.name,
        "author.username": author.name,
        "author.display_name": author.display_name,
        "author.tag": str(author),
        "guild.name": guild.name,
        "server.name": guild.name,
        "channel.name": getattr(channel, "name", "") or "",
        "channel.topic": getattr(channel, "topic", None) or "N/A",
        "channel.category_name": getattr(getattr(channel, "category", None), "name", "N/A"),
    }
    if target is not None:
        raw.update(
            {
                "target.name": target.name,
                "target.display_name": target.display_name,
                "target": str(target),
            }
        )
    return {key: sanitize_input(str(value)) for key, value in raw.items()}


async def send_cc_help(
    ctx,
    row: dict,
    error: str | None = None,
) -> None:
    from bot.slug.compat import COLORS
    from bot.slug.customcommand.actions import required_permissions_for

    name = row["name"]
    schema = _normalize_schema(row.get("args_schema"))

    params_display = ", ".join(f"`{a['name']}`" for a in schema) or "None"

    args_syntax = " ".join(
        f"({a['name']}...)"
        if a.get("kind") == "rest"
        else f"({a['name']})"
        if a.get("kind") == "required"
        else f"[{a['name']}]"
        for a in schema
    )
    syntax = f"{ctx.prefix}{name}{(' ' + args_syntax) if args_syntax else ''}"

    example_args = " ".join(f"<{a['name']}>" for a in schema)
    example = f"{ctx.prefix}{name}{(' ' + example_args) if example_args else ''}"

    needed_perms = required_permissions_for(row.get("script", ""))
    perms = ", ".join(sorted(needed_perms)).replace("_", " ").title() if needed_perms else "None"

    embed = discord.Embed(
        title=f"Command: {name}",
        description="> Custom command",
        color=COLORS.NEUTRAL,
    )
    embed.add_field(
        name="Permissions",
        value=perms,
        inline=True,
    )
    embed.add_field(
        name="Parameters",
        value=params_display,
        inline=True,
    )
    embed.add_field(
        name="Usage",
        value=f"```\nSyntax: {syntax}\nExample: {example}\n```",
        inline=False,
    )
    if error:
        embed.add_field(name="Error", value=error, inline=False)
    embed.set_footer(text="Module: Custom Command \u2022 Aliases: N/A")
    await ctx.send(embed=embed)


async def dispatch_custom_command(
    bot,
    ctx,
) -> bool:
    if not ctx.guild or ctx.invoked_with is None:
        return False

    name = ctx.invoked_with.lower()
    commands_map = await _load_commands(bot, ctx.guild.id)
    row = commands_map.get(name)
    if not row:
        return False

    if not await bot.is_owner(ctx.author):
        from bot.slug.compat import get_beta_premium_gate
        from bot.slug.compat import TIER_NAMES, get_effective_tier

        gate = await get_beta_premium_gate(bot, "customcommand")
        if gate:
            tier = await get_effective_tier(bot, ctx.author.id, ctx.guild.id if ctx.guild else None)
            if tier < gate["min_tier"]:
                tier_label = TIER_NAMES.get(gate["min_tier"], "Premium")
                await ctx.warn(
                    f"custom commands are in **premium beta** — requires **{tier_label}** or higher.\n**Reason:** {gate['reason']}"
                )
                return True

    from bot.slug.customcommand.restrictions import (
        is_explicitly_allowed,
        restriction_check,
    )

    denial = restriction_check(row, ctx)
    if denial:
        await ctx.send(denial)
        return True

    from bot.slug.customcommand.output import (
        apply_reactions,
        apply_role_actions,
        build_files,
        cooldown_remaining,
        create_thread,
        delete_trigger,
        extract_directives,
        resolve_channel,
        resolve_directive_refs,
        resolve_dm_target,
        set_cooldown,
    )

    base_script, output = extract_directives(row["script"])

    if output.cooldown:
        remaining = await cooldown_remaining(bot, ctx.guild.id, name, ctx.author.id)
        if remaining:
            await ctx.send(f"`{name}` is on cooldown — try again in {remaining}s.")
            return True

    after_prefix = ctx.message.content[len(ctx.prefix) :].lstrip()
    raw = after_prefix[len(ctx.invoked_with) :].strip()
    schema = row.get("args_schema") or []

    values, missing = tokenize_args(raw, schema)
    if missing:
        await send_cc_help(ctx, row)
        return True

    if output.dm_to:
        output.dm_to = resolve_directive_refs(output.dm_to, values)
    if output.respond_to:
        output.respond_to = resolve_directive_refs(output.respond_to, values)

    # Alfred: only the server owner may skip hierarchy checks.
    if output.no_hierarchy and ctx.author.id == ctx.guild.owner_id:
        ctx._modrole_bypass = True

    from bot.slug.customcommand.actions import (
        UsageNotice,
        check_permission,
        required_permissions_for,
        resolve_db_tags,
        run_actions,
    )
    from bot.slug.customcommand.variables import (
        inject_global_variables,
        punishment_extras,
        punishment_fallback_extras,
    )

    needed_perms = required_permissions_for(base_script)
    for perm in needed_perms:
        # Alfred: an allow-list entry never replaces the permission an action needs.
        if not await check_permission(ctx, perm):
            await ctx.send(f"You need the `{perm}` permission to use `{name}`.")
            return True

    extras = build_arg_extras(raw, schema, values)
    extras["command.name"] = name
    extras["command.user"] = sanitize_input(str(ctx.author))
    extras["command.user_id"] = str(ctx.author.id)
    extras["command.user_mention"] = ctx.author.mention
    extras["command.channel"] = ctx.channel.mention
    extras["command.channel_id"] = str(ctx.channel.id)
    extras["command.arg_count"] = extras["arg.count"]

    target = await resolve_target(ctx.guild, raw)

    class _FakeCommand:
        qualified_name = name

    ctx.command = _FakeCommand()

    try:
        from bot.slug.parser.parser import EmbedParser
        from bot.slug.parser.TagScript.executor import ActionExecutor

        raw_script, global_extras = await inject_global_variables(
            base_script, bot=bot, member=ctx.author, target=target
        )
        extras.update(global_extras)
        for key, value in identity_extras(ctx, target).items():
            if "." in key:
                extras[key] = value
            else:
                extras.setdefault(key, value)
        raw_script = resolve_arg_fallbacks(raw_script, extras)
        script = ActionExecutor._replace_placeholders(raw_script, ctx, target=target, extras=extras)
        script = await resolve_db_tags(bot, ctx.guild.id, script)
        case_extras = punishment_fallback_extras(extras, target)
        for key, value in case_extras.items():
            script = script.replace("{" + key + "}", value)
        last_case = None
        notices: list[str] = []
        if needed_perms:
            script, notices, last_case = await run_actions(bot, ctx, script)
            if last_case:
                for key, value in punishment_extras(last_case).items():
                    script = script.replace("{" + key + "}", value)
                role = last_case.get("role")
                if role is not None:
                    script = (
                        script.replace("{role.mention}", getattr(role, "mention", str(role)))
                        .replace("{role.name}", getattr(role, "name", str(role)))
                        .replace("{role.id}", str(getattr(role, "id", "")))
                    )
        if any(isinstance(notice, UsageNotice) for notice in notices):
            await send_cc_help(ctx, row, error=" / ".join(notices))
            return True
        script = neutralize_placeholders(script)
        if notices:
            if not output.silent and renders_embed(script):
                script = inject_failure_field(script, notices)
                notices = []
        for notice in notices:
            await ctx.send(f"-# {notice}")

        response = EmbedParser().parse(script)

        destination = ctx.channel
        if output.dm_to:
            dm_member = resolve_dm_target(ctx.guild, ctx.author, output.dm_to)
            # Alfred: only server members (resolve_dm_target), never arbitrary users.
            if dm_member is not None:
                destination = dm_member
        elif output.respond_to:
            redirected = resolve_channel(ctx.guild, output.respond_to)
            perms = redirected.permissions_for(ctx.author) if redirected is not None else None
            # Alfred: the invoker must be able to see and post in the target channel.
            if perms is not None and perms.view_channel and perms.send_messages:
                destination = redirected

        in_guild_channel = getattr(destination, "guild", None) is not None
        files = await build_files(response.attachments)

        async def _send(**kwargs) -> "discord.Message | None":
            if output.silent:
                return None
            if files:
                kwargs["files"] = files
            try:
                if destination is ctx.channel:
                    return await ctx.send(**kwargs)
                return await destination.send(**kwargs)
            except (discord.Forbidden, discord.HTTPException):
                return None

        msg = None
        normalized_script = script.replace("$v{page}", "{page}")
        pages = (
            [p.strip() for p in normalized_script.split("{page}") if p.strip()]
            if "{page}" in normalized_script
            else []
        )

        if pages and not output.silent and in_guild_channel:
            from cogs.setup.modules.pagination.main import PaginationView

            response_page1 = EmbedParser().parse(pages[0])
            view = PaginationView(bot)
            if response_page1.embeds:
                msg = await _send(
                    content=response_page1.content, embeds=response_page1.embeds, view=view
                )
            else:
                msg = await _send(content=response_page1.content or pages[0], view=view)

            if msg is not None:
                pag_name = f"cc_{msg.id}"
                await bot.db.execute(
                    "INSERT INTO public.pagination (guild_id, name) VALUES ($1, $2) ON CONFLICT (guild_id, name) DO NOTHING",
                    ctx.guild.id,
                    pag_name,
                )
                for i, page_script in enumerate(pages, 1):
                    await bot.db.execute(
                        "INSERT INTO public.pagination_pages (guild_id, name, page_number, embed_code) "
                        "VALUES ($1, $2, $3, $4) ON CONFLICT (guild_id, name, page_number) DO UPDATE SET embed_code = EXCLUDED.embed_code",
                        ctx.guild.id,
                        pag_name,
                        i,
                        page_script,
                    )
                await bot.db.execute(
                    "INSERT INTO public.pagination_messages (message_id, guild_id, name, current_page) "
                    "VALUES ($1, $2, $3, 1) ON CONFLICT (message_id) DO UPDATE SET guild_id = $2, name = $3, current_page = 1",
                    msg.id,
                    ctx.guild.id,
                    pag_name,
                )
        else:
            render = EmbedParser().parse(pages[0]) if pages else response
            view = render.view or discord.utils.MISSING
            if render.embeds:
                msg = await _send(content=render.content, embeds=render.embeds, view=view)
            elif render.content or view is not discord.utils.MISSING or files:
                msg = await _send(content=render.content, view=view)
            elif (
                last_case
                and last_case.get("type") in ("role_add", "role_remove")
                and not output.silent
            ):
                member = last_case.get("member")
                role = last_case.get("role")
                member_mention = getattr(member, "mention", None) or str(member or "user")
                role_mention = (
                    getattr(role, "mention", None) or f"**{getattr(role, 'name', 'role')}**"
                )
                if last_case.get("type") == "role_add":
                    text = f"Added {role_mention} to {member_mention}."
                else:
                    text = f"Removed {role_mention} from {member_mention}."
                try:
                    msg = await ctx.approve(text)
                except (discord.Forbidden, discord.HTTPException):
                    msg = None

        await apply_reactions(msg or ctx.message, response.reactions)
        if in_guild_channel:
            await create_thread(msg, response.thread_name)
        for notice in await apply_role_actions(ctx, response.extra_actions):
            await ctx.send(f"-# {notice}")
        if output.delete_trigger:
            await delete_trigger(ctx)
        if output.cooldown:
            await set_cooldown(bot, ctx.guild.id, name, ctx.author.id, output.cooldown)
    except Exception:
        log.exception("Custom command failed guild=%s name=%s", ctx.guild.id, name)
        await ctx.send("Something went wrong running that command.")

    return True
