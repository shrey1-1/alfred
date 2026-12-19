"""Entry point: python -m bot.main"""

import asyncio
import logging
import pkgutil
import time

import aiohttp
import discord
import fluxwave
from discord.ext import commands

import cogs
from bot import command_sync, config, db, errors, net, squall
from bot.context import Context, LockSettings
from bot.slug.memstore import MemoryRedis, NoAssetCache, RateLimiter, UserCache

log = logging.getLogger("alfred")


class Alfred(commands.Bot):
    DEFAULT_PREFIX = "!"

    def __init__(self, cfg: config.Config):
        intents = discord.Intents.default()
        intents.message_content = True  # prefix commands; see PLAN.md for the 10k-user limit
        # Member join/leave/update events (welcome, auto-role, role restore, jail release
        # lookups). Needs "Server Members Intent" switched on in the Developer Portal.
        intents.members = True
        super().__init__(
            command_prefix=self._prefix,
            intents=intents,
            owner_ids=set(cfg.owner_ids) or None,
            case_insensitive=True,
            help_command=None,  # replaced by the hybrid /help in cogs.core
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False),
        )
        self.cfg = cfg
        self.started_at = time.time()
        self._noprefix: dict[int, set[int]] = {}
        # What slug-derived code expects from slug's bot (see bot/slug/memstore.py).
        self.redis = MemoryRedis()
        self.ratelimiter = RateLimiter()
        self.user_cache = UserCache(self)
        self.asset_cache = NoAssetCache()
        self.cluster_id = 0  # slug ran several processes; Alfred is one
        self.ipc = None  # slug's dashboard link; its callers check for None
        self.flux = fluxwave.Pool.default()  # Lavalink nodes; cogs/music connects them
        self.lavalink = None  # cogs/music's LavalinkManager, set when it loads
        self.pool = None
        self.db = None  # same pool; the name slug-derived cogs use
        self.session: aiohttp.ClientSession | None = None
        self.settings: db.GuildSettings

    async def _prefix(self, bot, message: discord.Message) -> list[str]:
        prefix = self.DEFAULT_PREFIX
        if message.guild:
            prefix = await self.settings.get(message.guild.id, "prefix") or self.DEFAULT_PREFIX
        prefixes = commands.when_mentioned_or(prefix)(bot, message)
        if await self.uses_noprefix(message):
            prefixes.append("")  # must stay last: it matches everything
        return prefixes

    async def noprefix_members(self, guild_id: int) -> set[int]:
        if guild_id not in self._noprefix:
            rows = await self.pool.fetch(
                "SELECT user_id FROM noprefix WHERE guild_id = $1", guild_id
            )
            self._noprefix[guild_id] = {r["user_id"] for r in rows}
        return self._noprefix[guild_id]

    async def uses_noprefix(self, message: discord.Message) -> bool:
        """Opted in, and still an administrator of this server (or a bot owner)."""
        author = message.author
        return (
            message.guild is not None
            and isinstance(author, discord.Member)
            and (author.guild_permissions.administrator or author.id in (self.owner_ids or ()))
            and author.id in await self.noprefix_members(message.guild.id)
        )

    async def setup_hook(self) -> None:
        self.pool = await db.connect(
            self.cfg.postgres_dsn, self.cfg.postgres_min_size, self.cfg.postgres_max_size
        )
        self.db = self.pool
        self.session = net.public_session()  # only used for user-supplied URLs
        await db.migrate(self.pool)
        self.settings = db.GuildSettings(self.pool)
        for mod in pkgutil.iter_modules(cogs.__path__, "cogs."):
            if mod.ispkg:
                await self.load_extension(mod.name)
                log.info("loaded %s", mod.name)
        await command_sync.record_changes(self)
        # In the background: a sync can take most of a minute, and the bot (anti-nuke
        # included) must not stay offline that long after every update.
        self._slash_sync_task = asyncio.create_task(self._sync_slash())

    async def _sync_slash(self) -> None:
        """New code's slash commands reach Discord without a manual `sync`."""
        try:
            await command_sync.sync_slash(self)
        except discord.HTTPException:
            log.exception("slash command sync failed; run `sync` to retry")

    async def get_context(self, origin, *, cls=Context):
        ctx = await super().get_context(origin, cls=cls)
        if ctx.guild and ctx.command:
            ctx.settings = LockSettings(
                self,
                ctx.guild,
                await self.settings.get(ctx.guild.id, "lock_role_id"),
                await self.settings.get(ctx.guild.id, "lock_ignore_ids"),
            )
        return ctx

    async def on_ready(self) -> None:
        via = "squall" if squall.using_squall() else "Discord directly"
        log.info("online as %s in %d servers, REST via %s", self.user, len(self.guilds), via)

    async def on_command_error(self, ctx: commands.Context, error: Exception) -> None:
        await errors.handle(ctx, error)

    async def close(self) -> None:
        await super().close()
        if self.session:
            await self.session.close()
        if self.pool:
            await self.pool.close()


async def main() -> None:
    cfg = config.load()
    discord.utils.setup_logging(level=getattr(logging, cfg.log_level, logging.INFO))
    background = []  # keep a reference so the task is not garbage-collected
    if cfg.squall_url:
        squall.direct_webhooks()
        await squall.check(cfg.squall_url)  # decide before login so login uses it
        background.append(asyncio.create_task(squall.watch(cfg.squall_url)))
    async with Alfred(cfg) as bot:
        await bot.start(cfg.token)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
