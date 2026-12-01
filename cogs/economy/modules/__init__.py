# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
"""Mixin packages that compose the Economy cog.

Importing from this package re-exports each mixin so callers can do:

    from cogs.economy.modules import EarnMixin, GamblingMixin
"""

from __future__ import annotations

from cogs.economy.modules.companies import CompaniesMixin
from cogs.economy.modules.core import CoreMixin
from cogs.economy.modules.daily import DailyMixin
from cogs.economy.modules.earn import EarnMixin
from cogs.economy.modules.gambling import GamblingMixin
from cogs.economy.modules.lottery import LotteryMixin
from cogs.economy.modules.profile import ProfileMixin
from cogs.economy.modules.quests import QuestsMixin
from cogs.economy.modules.shares import SharesMixin
from cogs.economy.modules.shop import ShopMixin

__all__ = [
    "CompaniesMixin",
    "CoreMixin",
    "DailyMixin",
    "EarnMixin",
    "GamblingMixin",
    "LotteryMixin",
    "ProfileMixin",
    "QuestsMixin",
    "SharesMixin",
    "ShopMixin",
]
