"""The admin's pages: the queues, one ticket with its run, and the decisions on it."""

from typing import Annotated

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from core.clock import Clock
from core.types import JsonValue
from helpdesk.dto.message_dto import Message
from helpdesk.dto.run_snapshot_dto import RunSnapshot
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.enums.author import Author
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.enums.ticket_status import TicketStatus
from helpdesk.machines.ticket_machine import LIVE
from helpdesk.protocols.decide_ticket_protocol import Button, TicketDecider
from helpdesk.protocols.retry_ticket_protocol import TicketRetrier
from helpdesk.protocols.sync_ticket_protocol import TicketSyncer
from helpdesk.protocols.tickets_protocol import Tickets

# The tabs of the admin page: a key, a label and the statuses it lists (None lists every one).
TABS: tuple[tuple[str, str, frozenset[TicketStatus] | None], ...] = (
    ("review", "Needs reply", frozenset({TicketStatus.AWAITING_REVIEW})),
    ("auto", "Answered automatically", frozenset({TicketStatus.ANSWERED})),
    ("open", "Waiting on customer", frozenset({TicketStatus.OPEN})),
    ("progress", "In progress", frozenset({TicketStatus.RECEIVED})),
    ("closed", "Closed", frozenset({TicketStatus.CLOSED})),
    ("failed", "Failed", frozenset({TicketStatus.FAILED})),
    ("all", "All", None),
)
type Admin = Annotated[str, Form(min_length=1, max_length=60)]


def admin_router(
    store: Tickets,
    sync: TicketSyncer,
    decide: TicketDecider,
    retry: TicketRetrier,
    clock: Clock,
    templates: Jinja2Templates,
) -> APIRouter:
    """Build the admin's pages. They are open to anyone: this is a local demo."""
    router = APIRouter()

    def page(
        request: Request, tab: str, selected: Ticket | None, run: RunSnapshot | None
    ) -> HTMLResponse:
        """The tabs and the list of one tab, beside one ticket when one is open."""
        tickets = sync.live(store.list())
        key, _, statuses = next((t for t in TABS if t[0] == tab), TABS[0])
        proposal = None if run is None else run.proposal
        working = selected is not None and selected.status in LIVE and proposal is None
        return templates.TemplateResponse(
            request,
            "admin.html",
            {
                "tabs": [
                    (k, label, sum(1 for t in tickets if s is None or t.status in s))
                    for k, label, s in TABS
                ],
                "tab": key,
                "tickets": [t for t in tickets if statuses is None or t.status in statuses],
                "ticket": selected,
                "run": None if run is None else run.detail,
                "proposal": proposal if selected is not None and selected.status in LIVE else None,
                "working": working,
                "classification": _classification(run),
                # A list reloads while a new ticket is being read; a ticket while its run works,
                # never while it shows the reply box, which a reload would wipe.
                "refresh": working
                if selected is not None
                else any(t.status == TicketStatus.RECEIVED for t in tickets),
            },
        )

    @router.get("/admin", response_class=HTMLResponse)
    def queues(request: Request, tab: str = "review") -> HTMLResponse:
        """The admin's queues."""
        return page(request, tab, None, None)

    @router.get("/admin/tickets/{ticket_id}", response_class=HTMLResponse)
    def ticket(request: Request, ticket_id: str, tab: str = "all") -> HTMLResponse:
        """One ticket: its thread, classification, the decision it waits for and its run."""
        found, run = sync.execute(store.get(ticket_id))
        return page(request, tab, found, run)

    @router.post("/admin/tickets/{ticket_id}/decision")
    def decision(
        ticket_id: str,
        turn: Annotated[int, Form()],
        do: Annotated[Button, Form()],
        admin: Admin,
        reply: Annotated[str, Form(max_length=2000)] = "",
    ) -> RedirectResponse:
        """Resume the paused run with what the pressed button stands for."""
        decide.execute(ticket_id, turn, do, reply, admin.strip())
        return _back(ticket_id)

    @router.post("/admin/tickets/{ticket_id}/retry")
    def retry_ticket(ticket_id: str) -> RedirectResponse:
        """Replay a failed ticket's run."""
        retry.execute(ticket_id)
        return _back(ticket_id)

    @router.post("/admin/tickets/{ticket_id}/close")
    def close(ticket_id: str) -> RedirectResponse:
        """Close a failed ticket; its run stays failed."""
        now = clock.now()
        found = store.get(ticket_id)
        note = Message(Author.SYSTEM, "", "Ticket closed.", now)
        store.fire(ticket_id, TicketEvent.CLOSE_FAILED, found.status, now, note)
        return _back(ticket_id)

    return router


def _back(ticket_id: str) -> RedirectResponse:
    """Go back to the ticket's page after an action."""
    return RedirectResponse(f"/admin/tickets/{ticket_id}", status.HTTP_303_SEE_OTHER)


def _classification(run: RunSnapshot | None) -> JsonValue:
    """The ticket's classification: from the waiting proposal, the last decided one, or the
    finished run's result."""
    if run is None:
        return None
    if run.proposal is not None:
        return run.proposal.classification
    approvals = run.detail.get("approvals")
    if isinstance(approvals, list) and approvals:
        return _field(_field(approvals[-1], "payload"), "classification")
    return _field(run.detail.get("result"), "classification")


def _field(value: JsonValue, key: str) -> JsonValue:
    """`value[key]` when `value` is an object, else None."""
    return value.get(key) if isinstance(value, dict) else None
