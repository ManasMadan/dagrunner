"""A small helpdesk that runs every ticket as a `helpdesk` workflow on dagrunner.

Thin like every module's: the app, the store and the routers load FastAPI or SQLAlchemy, so
they are imported by file path, from `helpdesk.helpdesk_module`.
"""

from helpdesk.dto.delivery_dto import Delivery
from helpdesk.dto.delivery_request_dto import DeliveryRequest
from helpdesk.dto.message_dto import Message
from helpdesk.dto.run_snapshot_dto import RunSnapshot
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.enums.author import Author
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.enums.ticket_status import TicketStatus
from helpdesk.errors.base_error import HelpdeskError
from helpdesk.errors.no_run_error import NoRun
from helpdesk.errors.platform_unavailable_error import PlatformUnavailable
from helpdesk.errors.ticket_not_found_error import TicketNotFound
from helpdesk.machines.ticket_machine import TICKET_MACHINE
from helpdesk.protocols.platform_protocol import Platform
from helpdesk.protocols.tickets_protocol import Tickets
from helpdesk.schemas.helpdesk_settings import HelpdeskSettings

__all__ = [
    "TICKET_MACHINE",
    "Author",
    "Delivery",
    "DeliveryRequest",
    "HelpdeskError",
    "HelpdeskSettings",
    "Message",
    "NoRun",
    "Platform",
    "PlatformUnavailable",
    "RunSnapshot",
    "Ticket",
    "TicketEvent",
    "TicketNotFound",
    "TicketStatus",
    "Tickets",
]
