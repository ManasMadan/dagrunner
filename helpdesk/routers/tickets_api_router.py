"""The JSON view of a ticket, for scripts and tests."""

from fastapi import APIRouter

from helpdesk.protocols.sync_ticket_protocol import TicketSyncer
from helpdesk.protocols.tickets_protocol import Tickets
from helpdesk.schemas.ticket_answer import TicketAnswer


def tickets_api_router(store: Tickets, sync: TicketSyncer) -> APIRouter:
    """Build `GET /api/tickets/{ticket_id}` over the store."""
    router = APIRouter()

    @router.get("/api/tickets/{ticket_id}")
    def get_ticket(ticket_id: str) -> TicketAnswer:
        """The ticket in step with its run, with its thread and the waiting pause, so a script
        can read its kind, its turn and its tool or draft."""
        ticket, run = sync.execute(store.get(ticket_id))
        return TicketAnswer.of(ticket, None if run is None else run.approval_payload)

    return router
