# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cogs.setup.tickets.utils import (
        get_ticket_config,
        is_ticket_channel,
        get_ticket,
        is_ticket_support,
        create_ticket,
        close_ticket,
        reopen_ticket,
        delete_ticket,
        create_transcript,
        log_ticket_member_change,
        update_ticket_priority,
        inactivity_check_loop,
    )
    from cogs.setup.tickets.views import (
        TicketOpenView,
        TicketControlView,
        TicketClosedView,
        _CloseRequestView,
    )

__all__ = [
    "get_ticket_config",
    "is_ticket_channel",
    "get_ticket",
    "is_ticket_support",
    "create_ticket",
    "close_ticket",
    "reopen_ticket",
    "delete_ticket",
    "create_transcript",
    "TicketOpenView",
    "TicketControlView",
    "TicketClosedView",
    "_CloseRequestView",
]
