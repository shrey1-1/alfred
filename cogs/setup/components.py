# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
"""UI components used by the Config cog — re-exports views from their feature modules for a single entry point."""

from __future__ import annotations

from cogs.setup.giveaway_feature import GiveawayView
from cogs.setup.tickets.views import (
    TicketClosedView,
    TicketControlView,
    TicketOpenView,
    TicketPanelView,
    _CloseRequestView,
)

__all__ = [
    "GiveawayView",
    "TicketClosedView",
    "TicketControlView",
    "TicketOpenView",
    "TicketPanelView",
    "_CloseRequestView",
]
