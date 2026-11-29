# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from discord.ext import tasks
import json
from cogs.setup.modules._header import *  # noqa: F401,F403
from bot.slug.compat import enforce_limit
from bot.slug.customcommand.dispatch import (
    invalidate_cache as _cc_invalidate,
    build_arg_extras,
    tokenize_args as tokenize_cc_args,
    resolve_target as resolve_cc_target,
    resolve_arg_fallbacks as resolve_cc_fallbacks,
    neutralize_placeholders,
    _normalize_schema,
)
from bot.slug.customcommand.actions import (
    check_permission,
    required_permissions_for,
)
from bot.slug.customcommand.restrictions import _normalize_restrictions

_NAME_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_ARG_RE = re.compile(r"^(\(|<|\[)([a-zA-Z][\w-]*)(\.\.\.)?(\)|>|\])$")
_SEPARATOR_RE = re.compile(r"(?:^|\s)(--|=>|->)(?:\s|$)")

_RESERVED_NAMES = {"customcommand", "cc", "customcommands"}


def _split_definition(text: str) -> tuple[str, str] | None:
    match = _SEPARATOR_RE.search(text)
    if not match:
        return None
    definition = text[: match.start()].strip()
    response = text[match.end() :].strip()
    return definition, response


def _parse_args_schema(tokens: list[str]) -> list[dict] | str:
    schema = []
    seen_rest = False
    for tok in tokens:
        if seen_rest:
            return f"`{tok}` cannot follow a rest argument (`...`) — it must be last."
        m = _ARG_RE.match(tok)
        if not m:
            return (
                f"invalid argument declaration: `{tok}` (use `(name)`, `[name]`, or `[name...]`)."
            )
        opening, name, rest, closing = m.groups()
        expected = {"(": ")", "<": ">", "[": "]"}[opening]
        if closing != expected:
            return f"mismatched brackets in argument declaration: `{tok}`."
        kind = "rest" if rest else ("optional" if opening == "[" else "required")
        if kind == "rest":
            seen_rest = True
        schema.append({"name": name, "kind": kind})
    return schema


class CustomCommandMixin(MixinMeta):
    @hybrid_group(
        name="customcommand",
        aliases=["cc", "customcommands"],
        description="create and manage server-specific custom commands.",
    )
    async def customcommand(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @customcommand.command(
        name="set",
        description="create or update a custom command.",
        brief="greet (member) [message...] -- Hello {member}! {message|Welcome.}",
    )
    @FakePerms("manage_guild")
    async def customcommand_set(
        self,
        ctx: Context,
        *,
        args: str,
    ):
        split = _split_definition(args)
        if not split:
            return await ctx.error(
                "missing separator — use `--`, `=>`, or `->` between the command definition and its response."
            )
        definition, response = split
        if not response:
            return await ctx.error("the response cannot be empty.")

        def_tokens = definition.split()
        if not def_tokens:
            return await ctx.error("missing command name.")

        name = def_tokens[0].lower()
        if not _NAME_RE.match(name):
            return await ctx.error(
                "invalid name — use lowercase letters, numbers, `_`, or `-` (max 32 characters)."
            )
        if name in _RESERVED_NAMES or ctx.bot.get_command(name) is not None:
            return await ctx.error(f"`{name}` is already a command name and can't be used.")

        schema = _parse_args_schema(def_tokens[1:])
        if isinstance(schema, str):
            return await ctx.error(schema)

        needed_perms = required_permissions_for(response)
        for perm in needed_perms:
            if not await check_permission(ctx, perm):
                return await ctx.error(
                    f"this response uses an action that needs the `{perm}` permission, which you don't have."
                )

        existing = await ctx.bot.db.fetchrow(
            "SELECT id FROM customcommands.commands WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if not existing:
            limit_err = await enforce_limit(
                ctx.bot,
                ctx,
                "customcommand",
                "SELECT COUNT(*) FROM customcommands.commands WHERE guild_id = $1",
                ctx.guild.id,
            )
            if limit_err:
                return await ctx.error(limit_err)

        schema_json = json.dumps(schema)

        if existing:
            await ctx.bot.db.execute(
                """UPDATE customcommands.commands
                SET args_schema = $3, script = $4, updated_at = NOW()
                WHERE guild_id = $1 AND name = $2""",
                ctx.guild.id,
                name,
                schema_json,
                response,
            )
            await ctx.bot.db.execute(
                """INSERT INTO customcommands.history (command_id, script, args_schema, restrictions, saved_by)
                VALUES ($1, $2, $3, '{}'::jsonb, $4)""",
                existing["id"],
                response,
                schema_json,
                ctx.author.id,
            )
        else:
            await ctx.bot.db.execute(
                """INSERT INTO customcommands.commands (guild_id, name, args_schema, script, created_by)
                VALUES ($1, $2, $3, $4, $5)""",
                ctx.guild.id,
                name,
                schema_json,
                response,
                ctx.author.id,
            )

        _cc_invalidate(ctx.guild.id)
        verb = "updated" if existing else "created"
        await ctx.approve(
            f"custom command `{name}` {verb}. run `{ctx.clean_prefix}cc preview {name}` to test it."
        )

    @customcommand.command(
        name="remove",
        aliases=["delete"],
        description="delete a custom command.",
        brief="greet",
    )
    @FakePerms("manage_guild")
    async def customcommand_remove(
        self,
        ctx: Context,
        name: str,
    ):
        name = name.lower()
        result = await ctx.bot.db.execute(
            "DELETE FROM customcommands.commands WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if result == "DELETE 0":
            return await ctx.error(f"no custom command named `{name}`.")
        _cc_invalidate(ctx.guild.id)
        await ctx.approve(f"custom command `{name}` removed.")

    @customcommand.command(
        name="show",
        description="show a custom command's saved definition.",
        brief="greet",
    )
    @FakePerms("manage_guild")
    async def customcommand_show(
        self,
        ctx: Context,
        name: str,
    ):
        name = name.lower()
        row = await ctx.bot.db.fetchrow(
            "SELECT * FROM customcommands.commands WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if not row:
            return await ctx.error(f"no custom command named `{name}`.")

        schema = _normalize_schema(row["args_schema"])
        args_display = (
            " ".join(
                (
                    f"({a['name']}...)"
                    if a["kind"] == "rest"
                    else f"({a['name']})"
                    if a["kind"] == "required"
                    else f"[{a['name']}]"
                )
                for a in schema
            )
            or "none"
        )

        embed = discord.Embed(
            title=f"Custom command: {name}",
            color=COLORS.NEUTRAL,
        )
        embed.add_field(name="Arguments", value=args_display, inline=False)
        embed.add_field(name="Enabled", value="yes" if row["enabled"] else "no", inline=True)
        needed_perms = required_permissions_for(row["script"])
        embed.add_field(
            name="Requires permission",
            value=", ".join(f"`{p}`" for p in sorted(needed_perms)) or "none",
            inline=True,
        )
        script_display = row["script"][:1000]
        embed.add_field(name="Response", value=f"```\n{script_display}\n```", inline=False)
        await ctx.send(embed=embed)

    @customcommand.command(
        name="list",
        description="list all custom commands for this server.",
    )
    @FakePerms("manage_guild")
    async def customcommand_list(
        self,
        ctx: Context,
    ):
        rows = await ctx.bot.db.fetch(
            "SELECT name, enabled FROM customcommands.commands WHERE guild_id = $1 ORDER BY name",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral("no custom commands set up yet.")

        entries = [f"**{r['name']}**" + ("" if r["enabled"] else " *(disabled)*") for r in rows]
        embeds = []
        for chunk in discord.utils.as_chunks(entries, 15):
            embed = discord.Embed(
                title="Custom commands",
                description="\n".join(chunk),
                color=COLORS.NEUTRAL,
            )
            embed.set_footer(text=f"{len(rows)} total")
            embeds.append(embed)

        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()

    @customcommand.command(
        name="preview",
        description="preview a custom command's rendered output.",
        brief="greet @user hello",
    )
    @FakePerms("manage_guild")
    async def customcommand_preview(
        self,
        ctx: Context,
        name: str,
        *,
        sample_args: str = "",
    ):
        name = name.lower()
        row = await ctx.bot.db.fetchrow(
            "SELECT * FROM customcommands.commands WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if not row:
            return await ctx.error(f"no custom command named `{name}`.")

        schema = _normalize_schema(row["args_schema"])
        values, missing = tokenize_cc_args(sample_args, schema)
        if missing:
            return await ctx.error(f"missing required argument for preview: `{missing}`")

        extras = build_arg_extras(sample_args, schema, values)
        target = await resolve_cc_target(ctx.guild, sample_args)

        from bot.slug.parser.TagScript.executor import ActionExecutor
        from bot.slug.customcommand.output import extract_directives
        from bot.slug.customcommand.variables import (
            inject_global_variables,
            punishment_fallback_extras,
        )

        base_script, output = extract_directives(row["script"])
        base_script, global_extras = await inject_global_variables(
            base_script, bot=ctx.bot, member=ctx.author, target=target
        )
        extras.update(global_extras)
        directive_note = (
            " — skipped in preview: "
            + ", ".join(f"`{{{d}}}`" for d in dict.fromkeys(output.directives))
            if output.directives
            else ""
        )
        raw_script = resolve_cc_fallbacks(base_script, extras)
        script = ActionExecutor._replace_placeholders(raw_script, ctx, target=target, extras=extras)
        for key, value in punishment_fallback_extras(extras, target).items():
            script = script.replace("{" + key + "}", value)
        script = neutralize_placeholders(script)
        normalized_script = script.replace("$v{page}", "{page}")
        if "{page}" in normalized_script:
            pages = [p.strip() for p in normalized_script.split("{page}") if p.strip()]
            if pages:
                response_page1 = EmbedParser().parse(pages[0])
                note = f"-# preview of `{name}` (page 1/{len(pages)} — navigation isn't available in preview, run the command for real to page through it){directive_note}"
                if response_page1.embeds:
                    await ctx.send(content=note, embeds=response_page1.embeds)
                else:
                    await ctx.send(content=f"{note}\n{response_page1.content or pages[0]}")
                return

        response = EmbedParser().parse(script)
        view = response.view or discord.utils.MISSING
        if response.embeds:
            await ctx.send(
                content=f"-# preview of `{name}`{directive_note}", embeds=response.embeds, view=view
            )
            if response.content:
                await ctx.send(response.content)
        elif response.content or view is not discord.utils.MISSING:
            await ctx.send(
                content=f"-# preview of `{name}`{directive_note}\n{response.content or ''}",
                view=view,
            )
        else:
            needed = required_permissions_for(base_script)
            if "manage_roles" in needed and not output.silent:
                await ctx.approve(
                    f"preview of `{name}`: role will be toggled here (auto-response).{directive_note}"
                )
            else:
                await ctx.neutral("that command produced no visible output.")

    @customcommand.command(
        name="enable",
        description="re-enable a disabled custom command.",
        brief="greet",
    )
    @FakePerms("manage_guild")
    async def customcommand_enable(
        self,
        ctx: Context,
        name: str,
    ):
        name = name.lower()
        result = await ctx.bot.db.execute(
            "UPDATE customcommands.commands SET enabled = TRUE WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if result == "UPDATE 0":
            return await ctx.error(f"no custom command named `{name}`.")
        _cc_invalidate(ctx.guild.id)
        await ctx.approve(f"custom command `{name}` enabled.")

    @customcommand.command(
        name="disable",
        description="disable a custom command without deleting it.",
        brief="greet",
    )
    @FakePerms("manage_guild")
    async def customcommand_disable(
        self,
        ctx: Context,
        name: str,
    ):
        name = name.lower()
        result = await ctx.bot.db.execute(
            "UPDATE customcommands.commands SET enabled = FALSE WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if result == "UPDATE 0":
            return await ctx.error(f"no custom command named `{name}`.")
        _cc_invalidate(ctx.guild.id)
        await ctx.approve(f"custom command `{name}` disabled.")

    async def _toggle_restriction(
        self,
        ctx: Context,
        name: str,
        target_str: str,
        bucket_name: str,
        add: bool,
    ):
        row = await ctx.bot.db.fetchrow(
            "SELECT id, restrictions FROM customcommands.commands WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if not row:
            return await ctx.error(f"no custom command named `{name}`.")

        resolved, kind = await resolve_target(ctx, target_str)
        if not resolved:
            return await ctx.error("couldn't resolve that user, role, or channel.")

        restrictions = _normalize_restrictions(row["restrictions"])
        bucket = restrictions.setdefault(bucket_name, {})
        ids = set(bucket.get(kind) or [])
        if add:
            ids.add(resolved.id)
        else:
            ids.discard(resolved.id)
        bucket[kind] = list(ids)

        await ctx.bot.db.execute(
            "UPDATE customcommands.commands SET restrictions = $1 WHERE id = $2",
            json.dumps(restrictions),
            row["id"],
        )
        _cc_invalidate(ctx.guild.id)

        mention = getattr(resolved, "mention", None) or getattr(resolved, "name", str(resolved.id))
        if bucket_name == "allow":
            msg = (
                f"{kind} {mention} can now use `{name}`."
                if add
                else f"{kind} {mention} is no longer explicitly allowed to use `{name}`."
            )
        else:
            msg = (
                f"{kind} {mention} is now denied from `{name}`."
                if add
                else f"{kind} {mention} is no longer denied from `{name}`."
            )
        await ctx.approve(msg)

    @customcommand.command(
        name="allow",
        description="allow a user, role, or channel to use a custom command.",
        brief="greet @Staff",
    )
    @FakePerms("manage_guild")
    async def customcommand_allow(self, ctx: Context, name: str, *, target: str):
        await self._toggle_restriction(ctx, name.lower(), target, "allow", True)

    @customcommand.command(
        name="unallow",
        description="remove an explicit allow entry from a custom command.",
        brief="greet @Staff",
    )
    @FakePerms("manage_guild")
    async def customcommand_unallow(self, ctx: Context, name: str, *, target: str):
        await self._toggle_restriction(ctx, name.lower(), target, "allow", False)

    @customcommand.command(
        name="deny",
        description="deny a user, role, or channel from using a custom command.",
        brief="greet @Muted",
    )
    @FakePerms("manage_guild")
    async def customcommand_deny(self, ctx: Context, name: str, *, target: str):
        await self._toggle_restriction(ctx, name.lower(), target, "deny", True)

    @customcommand.command(
        name="undeny",
        description="remove a deny entry from a custom command.",
        brief="greet @Muted",
    )
    @FakePerms("manage_guild")
    async def customcommand_undeny(self, ctx: Context, name: str, *, target: str):
        await self._toggle_restriction(ctx, name.lower(), target, "deny", False)

    @customcommand.command(
        name="requireperm",
        description="require a Discord permission to use a custom command, or 'clear' to remove.",
        brief="cleanup ManageMessages",
    )
    @FakePerms("manage_guild")
    async def customcommand_requireperm(self, ctx: Context, name: str, *, perms: str):
        name = name.lower()
        row = await ctx.bot.db.fetchrow(
            "SELECT id, restrictions FROM customcommands.commands WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if not row:
            return await ctx.error(f"no custom command named `{name}`.")

        restrictions = _normalize_restrictions(row["restrictions"])

        if perms.strip().lower() == "clear":
            restrictions["require_perms"] = []
            await ctx.bot.db.execute(
                "UPDATE customcommands.commands SET restrictions = $1 WHERE id = $2",
                json.dumps(restrictions),
                row["id"],
            )
            _cc_invalidate(ctx.guild.id)
            return await ctx.approve(f"cleared required permissions for `{name}`.")

        blank_perms = discord.Permissions()
        normalized = []
        for perm in perms.split():
            key = ActionExecutor._normalize_permission(perm)
            if not hasattr(blank_perms, key):
                return await ctx.error(f"`{perm}` isn't a real Discord permission.")
            normalized.append(perm)

        restrictions["require_perms"] = normalized
        await ctx.bot.db.execute(
            "UPDATE customcommands.commands SET restrictions = $1 WHERE id = $2",
            json.dumps(restrictions),
            row["id"],
        )
        _cc_invalidate(ctx.guild.id)
        await ctx.approve(f"`{name}` now requires: " + ", ".join(f"`{p}`" for p in normalized))

    @customcommand.command(
        name="restrictions",
        description="view a custom command's restrictions, or 'clear' to reset them.",
        brief="greet",
    )
    @FakePerms("manage_guild")
    async def customcommand_restrictions(self, ctx: Context, name: str, action: str = None):
        name = name.lower()
        row = await ctx.bot.db.fetchrow(
            "SELECT id, restrictions FROM customcommands.commands WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if not row:
            return await ctx.error(f"no custom command named `{name}`.")

        if action and action.lower() == "clear":
            await ctx.bot.db.execute(
                "UPDATE customcommands.commands SET restrictions = '{}'::jsonb WHERE id = $1",
                row["id"],
            )
            _cc_invalidate(ctx.guild.id)
            return await ctx.approve(f"cleared restrictions for `{name}`.")

        restrictions = _normalize_restrictions(row["restrictions"])
        allow = restrictions.get("allow") or {}
        deny = restrictions.get("deny") or {}
        require_perms = restrictions.get("require_perms") or []
        mention_fmt = {"user": "<@{}>", "role": "<@&{}>", "channel": "<#{}>"}

        def _fmt(bucket: dict, kind: str) -> str:
            ids = bucket.get(kind) or []
            if not ids:
                return "none"
            return ", ".join(mention_fmt[kind].format(i) for i in ids)

        embed = discord.Embed(title=f"Restrictions: {name}", color=COLORS.NEUTRAL)
        embed.add_field(name="Allowed users", value=_fmt(allow, "user"), inline=True)
        embed.add_field(name="Allowed roles", value=_fmt(allow, "role"), inline=True)
        embed.add_field(name="Allowed channels", value=_fmt(allow, "channel"), inline=True)
        embed.add_field(name="Denied users", value=_fmt(deny, "user"), inline=True)
        embed.add_field(name="Denied roles", value=_fmt(deny, "role"), inline=True)
        embed.add_field(name="Denied channels", value=_fmt(deny, "channel"), inline=True)
        embed.add_field(
            name="Required permissions",
            value=", ".join(f"`{p}`" for p in require_perms) or "none",
            inline=False,
        )
        await ctx.send(embed=embed)

    @tasks.loop(hours=1)
    async def _customcommand_pagination_sweep(self) -> None:
        if getattr(self.bot, "cluster_id", 0) != 0:
            return
        stale = await self.bot.db.fetch(
            """SELECT guild_id, name FROM public.pagination
            WHERE name ~ '^cc_[0-9]+$' AND created_at < NOW() - INTERVAL '48 hours'"""
        )
        if not stale:
            return
        for row in stale:
            await self.bot.db.execute(
                "DELETE FROM public.pagination_messages WHERE guild_id = $1 AND name = $2",
                row["guild_id"],
                row["name"],
            )
            await self.bot.db.execute(
                "DELETE FROM public.pagination WHERE guild_id = $1 AND name = $2",
                row["guild_id"],
                row["name"],
            )
