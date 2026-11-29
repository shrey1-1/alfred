# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import json
import time
from typing import Optional

import discord

from cogs.setup.modules._header import *

from .ids import looks_like_short_id, make_short_id
from .payload import ALL_COMPONENTS, build_payload, estimate_total_steps
from .quota import (
    MAX_MANUAL_BACKUPS_PER_USER,
    MAX_PAYLOAD_BYTES,
    check_manual_quota,
    check_payload_size,
)
from .restore import check_role_hierarchy, run_restore
from .state import ActiveRestoreRegistry, RestoreProgress
from .views import (
    BackupActionsView,
    COMPONENT_LABELS,
    ComponentPickerView,
    RestoreConfirmView,
)

from bot.slug.compat import make_progress_bar


_active_restores = ActiveRestoreRegistry()


def _is_guild_owner(
    ctx: Context,
) -> bool:
    if ctx.guild is None:
        return False
    if ctx.author.id == ctx.guild.owner_id:
        return True
    if ctx.author.id in ctx.bot.owner_ids:
        return True
    return False


_CHANNEL_GLYPHS = {
    0: "#",
    2: "🔊",
    5: "📣",
    13: "🎤",
    15: "🗂",
}


def _channel_glyph(
    type_id: int,
) -> str:
    return _CHANNEL_GLYPHS.get(type_id, "•")


async def _resolve_backup(
    db,
    raw_id: str,
    columns: str,
):
    if raw_id.isdigit():
        row = await db.fetchrow(
            f"SELECT {columns} FROM backups.backups WHERE id = $1 LIMIT 1",
            int(raw_id),
        )
        if row is not None:
            return row
    if looks_like_short_id(raw_id):
        return await db.fetchrow(
            f"SELECT {columns} FROM backups.backups WHERE short_id = $1 LIMIT 1",
            raw_id,
        )
    return None


def _build_channel_tree(
    payload: dict,
    max_chars: int = 500,
) -> str:
    categories = payload.get("categories") or []
    channels = payload.get("channels") or []

    cat_by_orig = {c["orig_id"]: c for c in categories}
    children: dict[Optional[int], list] = {}
    for ch in channels:
        children.setdefault(ch.get("category_orig"), []).append(ch)
    for cat_orig in cat_by_orig:
        children.setdefault(cat_orig, [])

    def _line(
        ch: dict,
        indent: str = "  ",
    ) -> str:
        glyph = _channel_glyph(int(ch.get("type") or 0))
        name = ch.get("name", "?")
        ow_count = len(ch.get("overwrites") or [])
        suffix = f"  ({ow_count} ow)" if ow_count else ""
        return f"{indent}{glyph} {name}{suffix}"

    lines: list[str] = []

    uncategorized = children.get(None, [])
    if uncategorized:
        lines.append("📁 (uncategorized)")
        for ch in sorted(uncategorized, key=lambda c: c.get("position") or 0):
            lines.append(_line(ch))

    for cat in sorted(categories, key=lambda c: c.get("position") or 0):
        ow_count = len(cat.get("overwrites") or [])
        suffix = f"  ({ow_count} ow)" if ow_count else ""
        lines.append(f"📁 {cat['name']}{suffix}")
        for ch in sorted(children.get(cat["orig_id"], []), key=lambda c: c.get("position") or 0):
            lines.append(_line(ch))

    if not lines:
        return "_no channels saved_"

    body = "\n".join(lines)
    if len(body) <= max_chars:
        return f"```\n{body}\n```"
    truncated = body[: max_chars - 30].rsplit("\n", 1)[0]
    return f"```\n{truncated}\n…\n```"


def _build_role_list(
    payload: dict,
    max_chars: int = 500,
) -> str:
    roles = payload.get("roles") or []
    if not roles:
        return "_no roles saved_"
    sorted_roles = sorted(roles, key=lambda r: -(r.get("position") or 0))
    lines = []
    for r in sorted_roles:
        name = r.get("name", "?")
        flag = ""
        if r.get("is_default"):
            flag = " (everyone)"
        elif r.get("managed"):
            flag = " (managed)"
        lines.append(f"• {name}{flag}")
    body = "\n".join(lines)
    if len(body) <= max_chars:
        return f"```\n{body}\n```"
    truncated = body[: max_chars - 30].rsplit("\n", 1)[0]
    return f"```\n{truncated}\n…\n```"


class BackupMixin(MixinMeta):
    @group(
        name="backup",
        description="Manage server backups (roles, channels, settings).",
        invoke_without_command=True,
    )
    async def backup(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @backup.command(
        name="create", description="Snapshot the server. Opens a component picker.", brief="slug HQ"
    )
    @FakePerms("administrator")
    async def backup_create(
        self,
        ctx: Context,
        *,
        name: Optional[str] = None,
    ) -> None:
        quota_err = await check_manual_quota(self.bot.db, ctx.author.id)
        if quota_err:
            return await ctx.warn(quota_err)

        view = ComponentPickerView(
            author_id=ctx.author.id,
            defaults=list(ALL_COMPONENTS),
            action_label="Create backup",
        )
        prompt = await ctx.send(
            "⚙️ Pick what to include in the backup:",
            view=view,
        )
        await view.wait()
        if view.cancelled or view.value is None:
            await prompt.edit(content="Backup cancelled.", view=None)
            return

        payload = build_payload(ctx.guild, view.value)
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        size_err = check_payload_size(len(raw))
        if size_err:
            return await prompt.edit(content=size_err, view=None)

        final_name = (name or f"{ctx.guild.name} · {time.strftime('%Y-%m-%d %H:%M')}")[:80]
        short_id = make_short_id()
        row = await self.bot.db.fetchrow(
            """
            INSERT INTO backups.backups (short_id, guild_id, creator_id, name, is_auto, components, payload, size_bytes)
            VALUES ($1, $2, $3, $4, FALSE, $5, $6::jsonb, $7)
            RETURNING id, short_id
            """,
            short_id,
            ctx.guild.id,
            ctx.author.id,
            final_name,
            view.value,
            raw.decode("utf-8"),
            len(raw),
        )

        counts = {
            "roles": len(payload.get("roles", [])),
            "categories": len(payload.get("categories", [])),
            "channels": len(payload.get("channels", [])),
            "emojis": len(payload.get("emojis", [])),
            "stickers": len(payload.get("stickers", [])),
        }
        breakdown = (
            "\n".join(f"· **{c}** {k}" for k, c in counts.items() if c > 0) or "· (settings only)"
        )

        total_backups = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM backups.backups WHERE creator_id = $1 AND is_auto = FALSE",
            ctx.author.id,
        )

        em = discord.Embed(
            color=COLORS.NEUTRAL,
            title=f"☁️ Backup created · `{row['short_id']}`",
            description=f"**{final_name}**",
            timestamp=ctx.message.created_at,
        )
        em.set_author(
            name=f"{ctx.author.display_name}",
            icon_url=ctx.author.display_avatar.url,
        )
        if ctx.guild.icon:
            em.set_thumbnail(url=ctx.guild.icon.url)
        em.add_field(
            name="Origin",
            value=f"{ctx.guild.name}\n`{ctx.guild.id}`",
            inline=True,
        )
        em.add_field(
            name="Slot",
            value=f"{total_backups} / {MAX_MANUAL_BACKUPS_PER_USER}",
            inline=True,
        )
        em.add_field(
            name="Contents",
            value=breakdown,
            inline=False,
        )
        em.add_field(
            name="Components saved",
            value=", ".join(view.value),
            inline=False,
        )
        em.set_footer(
            text=f"Load anywhere with {ctx.prefix}backup load {row['short_id']} · only target server owners can apply",
        )
        await prompt.edit(content=None, embed=em, view=None)

    @backup.command(
        name="list",
        description="List your backups across all servers.",
    )
    async def backup_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            """
            SELECT short_id, name, is_auto, components, size_bytes, created_at, guild_id
            FROM backups.backups
            WHERE creator_id = $1
               OR (is_auto = TRUE AND guild_id = $2)
            ORDER BY created_at DESC
            LIMIT 25
            """,
            ctx.author.id,
            ctx.guild.id if ctx.guild else 0,
        )
        if not rows:
            return await ctx.warn("You have no backups yet.")

        lines = []
        for r in rows:
            tag = "[auto]" if r["is_auto"] else "[manual]"
            origin = self.bot.get_guild(r["guild_id"])
            origin_label = origin.name if origin else f"guild {r['guild_id']}"
            lines.append(
                f"`{r['short_id']}` {tag} **{r['name']}**\n"
                f"   · from {origin_label}\n"
                f"   · {r['size_bytes'] / 1024:.1f} KB · <t:{int(r['created_at'].timestamp())}:R>"
            )
        em = discord.Embed(
            color=COLORS.NEUTRAL,
            title=f"Your backups",
            description="\n".join(lines),
        )
        em.set_footer(
            text=f"Manual quota: {MAX_MANUAL_BACKUPS_PER_USER} per user · auto: 5 per guild"
        )
        await ctx.send(embed=em)

    @backup.command(
        name="info", description="Show details for one of your backups.", brief="J28Sbjs"
    )
    async def backup_info(
        self,
        ctx: Context,
        backup_id: str,
    ) -> None:
        row = await _resolve_backup(
            self.bot.db,
            backup_id,
            "id, short_id, name, creator_id, is_auto, components, size_bytes, created_at, guild_id, payload",
        )
        if row is None:
            return await ctx.warn(f"Backup `{backup_id}` not found.")
        if row["creator_id"] != ctx.author.id and ctx.author.id not in ctx.bot.owner_ids:
            return await ctx.warn("You don't own this backup.")

        payload = row["payload"] if isinstance(row["payload"], dict) else json.loads(row["payload"])

        roles_count = len(payload.get("roles", []))
        channels_count = len(payload.get("channels", []))
        categories_count = len(payload.get("categories", []))
        emojis_count = len(payload.get("emojis", []))
        stickers_count = len(payload.get("stickers", []))

        origin = self.bot.get_guild(row["guild_id"])
        origin_label = origin.name if origin else f"guild `{row['guild_id']}`"

        em = discord.Embed(
            color=COLORS.NEUTRAL,
            title=f"☁️ Backup info · `{row['short_id']}`",
            description=(
                f"This backup doesn't contain any messages, members, or bans.\n\n"
                f"**Name:** {row['name']}\n"
                f"**Origin:** {origin_label}\n"
                f"**Created:** <t:{int(row['created_at'].timestamp())}:R> · "
                f"<t:{int(row['created_at'].timestamp())}:F>\n"
                f"**Type:** {'auto' if row['is_auto'] else 'manual'}\n"
                f"**Size:** {row['size_bytes'] / 1024:.1f} KB"
            ),
        )
        em.add_field(name="Channels", value=str(channels_count), inline=True)
        em.add_field(name="Roles", value=str(roles_count), inline=True)
        em.add_field(name="Categories", value=str(categories_count), inline=True)
        em.add_field(name="Emojis", value=str(emojis_count), inline=True)
        em.add_field(name="Stickers", value=str(stickers_count), inline=True)
        em.add_field(name="Components saved", value=", ".join(row["components"]), inline=False)
        em.add_field(name="Channel tree", value=_build_channel_tree(payload), inline=True)
        em.add_field(name="Roles", value=_build_role_list(payload), inline=True)
        em.set_footer(text=f"Use {ctx.prefix}backup load {row['short_id']} in the target server")

        view = BackupActionsView(
            author_id=ctx.author.id,
            short_id=row["short_id"],
            prefix=ctx.prefix,
        )
        await ctx.send(embed=em, view=view)

    @backup.command(name="delete", description="Delete one of your backups.", brief="J28Sbjs")
    async def backup_delete(
        self,
        ctx: Context,
        backup_id: str,
    ) -> None:
        row = await _resolve_backup(
            self.bot.db,
            backup_id,
            "id, short_id, creator_id",
        )
        if row is None:
            return await ctx.warn(f"Backup `{backup_id}` not found.")
        if row["creator_id"] != ctx.author.id and ctx.author.id not in ctx.bot.owner_ids:
            return await ctx.warn("You don't own this backup.")

        await self.bot.db.execute(
            "DELETE FROM backups.backups WHERE id = $1",
            row["id"],
        )
        await ctx.approve(f"Backup `{row['short_id']}` deleted.")

    @backup.command(
        name="load",
        description="Apply one of your backups to this server. Target server owner only.",
        brief="J28Sbjs",
    )
    async def backup_load(
        self,
        ctx: Context,
        backup_id: str,
    ) -> None:
        is_owner = _is_guild_owner(ctx)
        if not is_owner:
            extra_owner_id = await self.bot.db.fetchval(
                "SELECT user_id FROM public.extra_owners WHERE guild_id = $1 AND user_id = $2",
                ctx.guild.id,
                ctx.author.id,
            )
            if not extra_owner_id:
                return await ctx.warn(
                    "Only the **owner of this server** or the server's **extra owner** can apply a backup here."
                )

        hierarchy_error = check_role_hierarchy(ctx.guild)
        if hierarchy_error:
            return await ctx.warn(hierarchy_error)

        row = await _resolve_backup(
            self.bot.db,
            backup_id,
            "id, short_id, name, creator_id, components, payload, guild_id",
        )
        if row is None:
            return await ctx.warn(f"Backup `{backup_id}` not found.")
        if row["creator_id"] != ctx.author.id and ctx.author.id not in ctx.bot.owner_ids:
            return await ctx.warn(
                "You can only load backups you created. Ask the creator to load it."
            )

        payload = row["payload"] if isinstance(row["payload"], dict) else json.loads(row["payload"])
        defaults = list(row["components"])

        picker = ComponentPickerView(
            author_id=ctx.author.id,
            defaults=defaults,
            action_label="Continue",
        )
        prompt = await ctx.send(
            f"Loading backup **`{row['short_id']}`** — pick which components to apply:",
            view=picker,
        )
        await picker.wait()
        if picker.cancelled or picker.value is None:
            await prompt.edit(content="Load cancelled.", view=None)
            return

        selected = picker.value

        progress = RestoreProgress(
            backup_id=row["id"],
            backup_short_id=row["short_id"],
            guild_id=ctx.guild.id,
            user_id=ctx.author.id,
            components=selected,
        )
        progress.total_steps = estimate_total_steps(
            {k: payload.get(k) for k in selected if k in payload}
        )

        deny = await _active_restores.claim(progress)
        if deny:
            await prompt.edit(content=deny, view=None)
            return

        async def _on_confirmed(
            modal_inter: discord.Interaction,
        ) -> None:
            await modal_inter.response.send_message(
                f"Starting restore of backup `{row['short_id']}`. Track progress with `{ctx.prefix}backup status`.",
                ephemeral=False,
            )

            async def _run_and_summarise() -> None:
                try:
                    await run_restore(
                        ctx.guild,
                        payload,
                        selected,
                        progress,
                        wipe_first=True,
                        keep_channel_id=ctx.channel.id,
                    )
                finally:
                    await _active_restores.release(progress)

                ok = not progress.failed
                summary = discord.Embed(
                    color=COLORS.APPROVE if ok else COLORS.DENY,
                    title=("✅ Restore complete" if ok else "❌ Restore failed"),
                    description=(
                        f"**Backup:** `{row['short_id']}` · {row['name']}\n"
                        f"**Server:** {ctx.guild.name}"
                    ),
                )
                summary.add_field(
                    name="Steps",
                    value=f"{progress.completed_steps} / {progress.total_steps}",
                    inline=True,
                )
                summary.add_field(
                    name="Started",
                    value=f"<t:{int(progress.started_at)}:R>",
                    inline=True,
                )
                summary.add_field(
                    name="Finished",
                    value=f"<t:{int(time.time())}:R>",
                    inline=True,
                )
                summary.add_field(
                    name="Components",
                    value=", ".join(progress.components),
                    inline=False,
                )
                if progress.warnings:
                    head = progress.warnings[:10]
                    extra = len(progress.warnings) - len(head)
                    body = "\n".join(f"· {w}" for w in head)
                    if extra > 0:
                        body += f"\n_…and {extra} more_"
                    summary.add_field(
                        name=f"Warnings ({len(progress.warnings)})",
                        value=body[:1024],
                        inline=False,
                    )
                if progress.error:
                    summary.add_field(
                        name="Error",
                        value=f"```{progress.error[:1000]}```",
                        inline=False,
                    )
                summary.set_footer(
                    text=f"Triggered by {ctx.author.display_name}",
                    icon_url=ctx.author.display_avatar.url,
                )

                try:
                    await ctx.send(embed=summary)
                except discord.HTTPException:
                    pass

            asyncio.ensure_future(_run_and_summarise())

        async def _on_cancel() -> None:
            await _active_restores.release(progress)

        confirm = RestoreConfirmView(
            author_id=ctx.author.id,
            expected_name=ctx.guild.name,
            on_confirmed=_on_confirmed,
            on_cancel=_on_cancel,
        )
        await prompt.edit(
            content=(
                f"**You are about to overwrite/create roles & channels in this server.**\n"
                f"Click below, then type the server name (**{ctx.guild.name}**) to confirm."
            ),
            view=confirm,
        )

    @backup.command(
        name="status",
        description="Show progress for the active backup load in this server.",
    )
    @FakePerms("administrator")
    async def backup_status(
        self,
        ctx: Context,
    ) -> None:
        prog = _active_restores.get_for_guild(ctx.guild.id)
        if prog is None:
            active = _active_restores.active_count()
            return await ctx.warn(f"No restore running here. ({active} active globally.)")

        eta = prog.eta_seconds()
        eta_text = f"<t:{int(time.time() + eta)}:R>" if eta is not None else "calculating…"
        started_text = f"<t:{int(prog.started_at)}:R>"

        bar = make_progress_bar(prog.percent() / 100.0, length=10)

        em = discord.Embed(
            color=COLORS.NEUTRAL,
            title=f"Restoring backup `{prog.backup_short_id}`",
        )
        em.add_field(
            name="Progress",
            value=f"{bar} **{prog.percent():.1f}%**\n{prog.completed_steps}/{prog.total_steps} steps",
            inline=False,
        )
        em.add_field(
            name="Phase",
            value=f"**{prog.current_phase}**"
            + (f" — `{prog.current_item}`" if prog.current_item else ""),
            inline=True,
        )
        em.add_field(
            name="Up next",
            value=prog.next_phase or "—",
            inline=True,
        )
        em.add_field(
            name="Started · ETA",
            value=f"{started_text} · {eta_text}",
            inline=True,
        )
        em.add_field(
            name="Components",
            value=", ".join(prog.components),
            inline=False,
        )
        if prog.warnings:
            em.add_field(
                name=f"Warnings ({len(prog.warnings)})",
                value="\n".join(f"· {w}" for w in prog.warnings[-5:]),
                inline=False,
            )
        em.set_footer(
            text=f"Started by {prog.user_id} · use {ctx.prefix}backup status again to refresh"
        )
        await ctx.send(embed=em)

    @backup.command(
        name="auto",
        description="Toggle weekly auto-backup for this server (admin).",
        brief="enable",
    )
    @FakePerms("administrator")
    async def backup_auto(
        self,
        ctx: Context,
        state: Optional[str] = None,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT auto_enabled, auto_components, last_auto_at FROM backups.settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        current_state = row["auto_enabled"] if row else False
        components = (
            list(row["auto_components"])
            if row
            else ["roles", "channels", "categories", "overwrites", "settings"]
        )

        if state is None:
            last = (
                f"<t:{int(row['last_auto_at'].timestamp())}:R>"
                if row and row["last_auto_at"]
                else "never"
            )
            return await ctx.send(
                f"Auto backup: **{'on' if current_state else 'off'}**\n"
                f"Components: {', '.join(components)}\n"
                f"Last run: {last}\n"
                f"Use `{ctx.prefix}backup auto on` or `off` to toggle."
            )

        want = state.lower() in {"on", "enable", "true", "1", "yes"}
        await self.bot.db.execute(
            """
            INSERT INTO backups.settings (guild_id, auto_enabled, auto_components)
            VALUES ($1, $2, $3)
            ON CONFLICT (guild_id) DO UPDATE
                SET auto_enabled = EXCLUDED.auto_enabled
            """,
            ctx.guild.id,
            want,
            components,
        )
        await ctx.approve(f"Auto backup is now **{'on' if want else 'off'}**.")
