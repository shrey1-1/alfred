"""Server setup features from slug: welcome/goodbye/join DM, auto-role, boost
messages, reaction/button/vanity/booster roles, auto-responders and reactions,
custom commands, tags, embeds, sticky messages, aliases, command restrictions,
starboard, suggestions, giveaways, timers, counters, bump reminders, logging
and backups.

Copied from slug (https://github.com/slug-discord/slug), MIT License,
Copyright (c) 2026 slug. Composed like slug's own Config cog
(extensions/cogs/cfg/config.py), minus the parts Alfred doesn't have yet.
"""

import asyncio
from collections import defaultdict
import logging

import discord
from discord.ext import commands

from bot.slug.compat import CompositeMetaClass, MixinMeta
from bot.slug.customcommand.dispatch import dispatch_custom_command

from .autoresponders import _handle_autoresponders
from .giveaway_feature import GiveawayView, start_giveaway_loop
from .listeners import (
    AntiBotListenerMixin,
    BotOnlyListenerMixin,
    BoostListenerMixin,
    BumpListenerMixin,
    ButtonViewsMixin,
    GoodbyeListenerMixin,
    JoinDMListenerMixin,
    LevelingListenerMixin,
    ListenersMixin,
    LogListenersMixin,
    StarboardListenersMixin,
    StickymessageListenerMixin,
    TagListenerMixin,
    VanityListenerMixin,
    WelcomeListenerMixin,
)
from .modules.alias import AliasMixin
from .modules.antibot import AntiBotMixin
from .modules.application import ApplicationMixin
from .modules.application.views import (
    ApplicationDecision,
    ApplicationFormApply,
    ApplicationPanelView,
)
from .modules.autoreact import AutoreactMixin
from .modules.autoresponder import AutoresponderMixin
from .modules.autorole import AutoroleMixin
from .modules.backup import BackupMixin, start_auto_backup_loop, stop_auto_backup_loop
from .modules.boost import BoostMixin
from .modules.boosterrole import BoosterRoleMixin
from .modules.botonly import BotOnlyMixin
from .modules.bump import BumpMixin
from .modules.buttonrole import ButtonRoleMixin
from .modules.counter import CounterMixin
from .modules.customcommand import CustomCommandMixin
from .modules.disablecmd import DisableCmdMixin
from .modules.embed import EmbedMixin
from .modules.giveaway import GiveawayMixin
from .modules.goodbye import GoodbyeMixin
from .modules.joindm import JoinDMMixin
from .modules.level import LevelMixin
from .modules.logging import LogMixin
from .modules.pagination import PaginationMixin, PaginationView
from .modules.reactionrole import ReactionRoleMixin
from .modules.restrictcmd import RestrictCmdMixin
from .modules.starboard import StarboardMixin
from .modules.stickymessage import StickymessageMixin
from .modules.suggestions import SuggestionsMixin
from .modules.suggestions.views import SuggestionView
from .modules.tag import TagMixin
from .modules.ticket import TicketMixin
from .modules.timer import TimerMixin
from .modules.vanity import VanityMixin
from .modules.vcnotify import VcNotifyMixin
from .modules.wlc import WelcomeMixin
from .tickets.utils import inactivity_check_loop
from .tickets.views import (
    DynamicTicketJoinApprove,
    TicketClosedView,
    TicketControlView,
    TicketOpenView,
)

log = logging.getLogger(__name__)


class Setup(
    AliasMixin,
    AntiBotMixin,
    BotOnlyMixin,
    AntiBotListenerMixin,
    BotOnlyListenerMixin,
    AutoreactMixin,
    AutoresponderMixin,
    AutoroleMixin,
    BackupMixin,
    BoostMixin,
    BoosterRoleMixin,
    BumpMixin,
    ButtonRoleMixin,
    CounterMixin,
    CustomCommandMixin,
    DisableCmdMixin,
    EmbedMixin,
    GiveawayMixin,
    GoodbyeMixin,
    JoinDMMixin,
    LevelMixin,
    LogMixin,
    PaginationMixin,
    ReactionRoleMixin,
    RestrictCmdMixin,
    StarboardMixin,
    StickymessageMixin,
    SuggestionsMixin,
    TagMixin,
    TicketMixin,
    ApplicationMixin,
    TimerMixin,
    VanityMixin,
    VcNotifyMixin,
    WelcomeMixin,
    ListenersMixin,
    LogListenersMixin,
    StarboardListenersMixin,
    ButtonViewsMixin,
    VanityListenerMixin,
    WelcomeListenerMixin,
    GoodbyeListenerMixin,
    BoostListenerMixin,
    StickymessageListenerMixin,
    JoinDMListenerMixin,
    TagListenerMixin,
    BumpListenerMixin,
    LevelingListenerMixin,
    MixinMeta,
    commands.Cog,
    metaclass=CompositeMetaClass,
):
    """Configure the server: greetings, roles, messages, community tools, logging."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        bot._bulk_delete_cache = {}
        self._antibot_channels: set[int] = set()
        self._antibot_whitelist: dict[int, set[int]] = {}
        self._antibot_loaded = False
        self._antibot_queue: asyncio.Queue = asyncio.Queue()
        # leveling (listeners/leveling.py)
        self._cooldowns: dict[int, dict[int, float]] = {}
        self._levelup_queues: dict[int, list] = defaultdict(list)
        self._levelup_tasks: dict[int, asyncio.Task] = {}
        self._role_semaphores: dict[int, asyncio.Semaphore] = {}

    async def cog_load(self) -> None:
        await super().cog_load()  # mixins chain their own startup (starboard, counters, ...)
        self.bot.add_view(SuggestionView(self.bot))
        self.bot.add_view(GiveawayView(self.bot))
        self.bot.add_view(PaginationView(self.bot))  # page buttons survive restarts
        # tickets and applications: buttons survive restarts, panels re-synced
        self.bot.add_view(TicketOpenView(self.bot))
        self.bot.add_view(TicketControlView(self.bot))
        self.bot.add_view(TicketClosedView(self.bot))
        self.bot.add_dynamic_items(DynamicTicketJoinApprove)
        self.bot.add_view(ApplicationPanelView(self.bot))
        self.bot.add_dynamic_items(ApplicationDecision, ApplicationFormApply)
        self.inactivity_task = asyncio.create_task(inactivity_check_loop(self.bot))
        self.ticket_timer_task = asyncio.create_task(self._ticket_timer_loop())
        self._panel_sync_task = asyncio.create_task(self._startup_sync_ticket_panels())
        self._voice_level_tick.start()
        self.giveaway_task = asyncio.create_task(start_giveaway_loop(self.bot))
        self._boosterrole_sweep.start()
        self._timer_loop.start()
        self._customcommand_pagination_sweep.start()
        start_auto_backup_loop(self.bot)
        self._antibot_task = asyncio.create_task(self._antibot_run())

    async def cog_unload(self) -> None:
        # Explicit: slug's mixins mix sync/async unload hooks, so a super() chain stops early.
        self.giveaway_task.cancel()
        self._antibot_task.cancel()
        self.inactivity_task.cancel()
        self.ticket_timer_task.cancel()
        self._panel_sync_task.cancel()
        for loop in (
            self._boosterrole_sweep,
            self._timer_loop,
            self._customcommand_pagination_sweep,
            self.bump_reminder_loop,
            self._voice_level_tick,
        ):
            loop.cancel()
        stop_auto_backup_loop()
        self.cog_unload_starboard()
        await LogListenersMixin.cog_unload(self)

    @commands.Cog.listener("on_message")
    async def _slug_message_features(self, message: discord.Message) -> None:
        """Auto-responders, and custom commands when no real command matched."""
        if message.author.bot or not message.guild:
            return
        try:
            await _handle_autoresponders(self.bot, message)
            ctx = await self.bot.get_context(message)
            if ctx.command is None and ctx.invoked_with:
                await dispatch_custom_command(self.bot, ctx)
        except Exception:
            log.exception("auto-responder/custom command failed in %s", message.guild.id)


async def setup(bot: commands.Bot):
    await bot.add_cog(Setup(bot))
