# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules.ticket._base import BaseTicketMixin
from cogs.setup.modules.ticket.admin import TicketAdminMixin
from cogs.setup.modules.ticket.claim import TicketClaimMixin
from cogs.setup.modules.ticket.events import TicketEventsMixin
from cogs.setup.modules.ticket.extra import TicketExtraCommandsMixin
from cogs.setup.modules.ticket.forms import TicketFormsMixin
from cogs.setup.modules.ticket.modal import TicketModalMixin
from cogs.setup.modules.ticket.option import TicketOptionMixin
from cogs.setup.modules.ticket.panel import TicketPanelMixin
from cogs.setup.modules.ticket.profiles import TicketProfilesMixin
from cogs.setup.modules.ticket.settings import TicketSettingsMixin
from cogs.setup.modules.ticket.support import TicketSupportMixin
from cogs.setup.modules.ticket.timers import TicketTimerMixin
from cogs.setup.modules.ticket.topic import TicketTopicMixin


class TicketMixin(
    TicketAdminMixin,
    TicketClaimMixin,
    TicketEventsMixin,
    TicketExtraCommandsMixin,
    TicketFormsMixin,
    TicketModalMixin,
    TicketOptionMixin,
    TicketPanelMixin,
    TicketProfilesMixin,
    TicketSettingsMixin,
    TicketSupportMixin,
    TicketTimerMixin,
    TicketTopicMixin,
    BaseTicketMixin,
):
    """Ticket subcommands for the Config cog."""
