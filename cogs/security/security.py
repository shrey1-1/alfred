# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import TYPE_CHECKING

from discord.ext import tasks
from discord.ext.commands import Cog

from bot.slug.compat import log
from bot.slug.compat import CompositeMetaClass, MixinMeta
from cogs.security.modules.antinuke import AntinukeMixin, RoleSnapshotMixin
from cogs.security.modules.antiraid import AntiRaidMixin
from cogs.security.modules.extraowner import ExtraOwnerMixin
from cogs.security.modules.filter import FilterMixin
from cogs.security.modules.guardian import GuardianMixin
from cogs.security.modules.listeners import ListenersMixin
from cogs.security.modules.quarantine import QuarantineMixin
from cogs.security.modules.verification import VerificationMixin
from cogs.security.modules.honeypot import HoneypotMixin
from cogs.security.guardian import AntiNukeGuardian
from cogs.security.guardianPW import GuardianPasswordEngine

if TYPE_CHECKING:
    from bot.slug.compat import Slug


class Security(
    FilterMixin,
    ListenersMixin,
    AntinukeMixin,
    RoleSnapshotMixin,
    AntiRaidMixin,
    ExtraOwnerMixin,
    VerificationMixin,
    QuarantineMixin,
    GuardianMixin,
    HoneypotMixin,
    MixinMeta,
    Cog,
    metaclass=CompositeMetaClass,
):
    """AntiNuke, antiraid, and server protection."""

    def __init__(
        self,
        bot: "Slug",
    ) -> None:
        self.bot = bot
        self._guardian = AntiNukeGuardian(bot)
        self.guardian_password = GuardianPasswordEngine(bot)
        self._guardian_sweep.start()

    async def cog_unload(self) -> None:
        self._guardian_sweep.cancel()
        self._guardian.shutdown()

    @tasks.loop(seconds=15.0)
    async def _guardian_sweep(self) -> None:
        try:
            await self.guardian_password.sweep_expired()
        except Exception as exc:
            log.warning("[guardian] sweep failed: %s", exc)
        try:
            self._guardian.prune()
        except Exception as exc:
            log.warning("[guardian] prune failed: %s", exc)
        try:
            self._sweep_filter_state()
        except Exception as exc:
            log.warning("[filter] sweep failed: %s", exc)

    @_guardian_sweep.before_loop
    async def _guardian_sweep_before(self) -> None:
        await self.bot.wait_until_ready()
