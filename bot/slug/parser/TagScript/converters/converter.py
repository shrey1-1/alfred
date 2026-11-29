# Copied from slug (https://github.com/slug-discord/slug), MIT License, Copyright (c) 2026 slug.
from contextlib import suppress

from discord.ext import commands
import discord
from bot.slug.parser.TagScript.objects import EmbedResponse


class EmbedConverter(commands.Converter):
    async def convert(self, ctx: commands.Context, argument: str) -> EmbedResponse:
        from bot.slug.parser.parser import EmbedParser
        from bot.slug.parser.TagScript.executor import ActionExecutor

        extras = {}
        if ctx.guild:
            try:
                from extensions.features.leveling import LevelData, required_xp

                data = await LevelData.fetch(ctx.bot, ctx.guild.id, ctx.author.id)
                cfg = await ctx.bot.db.fetchrow(
                    "SELECT formula_multiplier FROM level.config WHERE guild_id = $1",
                    ctx.guild.id,
                )
                multi = float(cfg["formula_multiplier"]) if cfg else 1.0
                rank = (
                    await ctx.bot.db.fetchval(
                        """SELECT COUNT(*) + 1 FROM level.member WHERE guild_id = $1
                       AND total_xp > (SELECT COALESCE(total_xp, 0) FROM level.member WHERE guild_id = $1 AND user_id = $2)""",
                        ctx.guild.id,
                        ctx.author.id,
                    )
                    or 1
                )
                req = required_xp(data.next_level, multi)
                extras = {
                    "level.new_rank": str(data.level),
                    "level.user_xp": str(data.xp),
                    "level.total_xp": str(data.total_xp),
                    "level.rank": str(rank),
                    "level.required_xp": str(req),
                    "level.next_rank": str(data.next_level),
                    "level": str(data.level),
                    "rank": str(rank),
                    "xp": str(data.xp),
                    "required.xp": str(req),
                    "next.level": str(data.next_level),
                    "total_xp": str(data.total_xp),
                }
            except Exception:
                pass

            try:
                members = list(ctx.guild.members)
                if getattr(ctx.bot.intents, "members", False) and not ctx.guild.chunked:
                    with suppress(Exception):
                        members = await ctx.guild.chunk(cache=False)
                tag_count = sum(
                    1
                    for m in members
                    if getattr(m, "primary_guild", None) is not None
                    and getattr(m.primary_guild, "identity_enabled", False)
                    and getattr(m.primary_guild, "id", None) == ctx.guild.id
                )
                extras["tags"] = str(tag_count)
                extras["tag_count"] = str(tag_count)
            except Exception:
                pass

        if "tags" not in extras:
            extras["tags"] = "0"
            extras["tag_count"] = "0"

        from bot.slug.parser.embeds import resolve_embed_references

        argument = await resolve_embed_references(ctx.bot, ctx.guild.id, argument)

        argument = ActionExecutor._replace_placeholders(argument, ctx, extras=extras)
        parser = EmbedParser()
        return parser.parse(argument)
