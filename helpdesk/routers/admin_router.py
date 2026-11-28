"""The admin's pages: the queues, one ticket with its run, and the actions on it."""

from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from core.clock import Clock
from core.types import JsonObject, JsonValue
from helpdesk.dto.message_dto import Message
from helpdesk.dto.run_snapshot_dto import RunSnapshot
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.enums.author import Author
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.enums.ticket_status import TicketStatus
from helpdesk.protocols.decide_ticket_protocol import TicketDecider
from helpdesk.protocols.sync_ticket_protocol import TicketSyncer
from helpdesk.protocols.tickets_protocol import Tickets
from helpdesk.services.sync_ticket_service import IN_FLIGHT

# The tabs of the admin page: a key, a label and the statuses it lists (None lists every one).
TABS: tuple[tuple[str, str, frozenset[TicketStatus] | None], ...] = (
    ("review", "Needs review", frozenset({TicketStatus.AWAITING_REVIEW})),
    ("auto", "Answered automatically", frozenset({TicketStatus.ANSWERED})),
    ("open", "Open", frozenset({TicketStatus.OPEN})),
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
    clock: Clock,
    templates: Jinja2Templates,
) -> APIRouter:
    """Build the admin's pages. They are open to anyone: this is a local demo."""
    router = APIRouter()

    def page(
        request: Request, tab: str, selected: Ticket | None, run: RunSnapshot | None
    ) -> HTMLResponse:
        """The tabs and the list of one tab, beside one ticket when one is open."""
        tickets = sync.in_flight(store.list())
        key, _, statuses = next((t for t in TABS if t[0] == tab), TABS[0])
        review = _review(run)
        waiting = run is not None and run.state == "awaiting_approval"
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
                "waiting": waiting,
                "draft": _text(review, "draft"),
                "classification": _object(review, "classification") or _result_classification(run),
                "refresh": _refreshes(selected, waiting, tickets),
            },
        )

    @router.get("/admin", response_class=HTMLResponse)
    def queues(request: Request, tab: str = "review") -> HTMLResponse:
        """The admin's queues."""
        return page(request, tab, None, None)

    @router.get("/admin/tickets/{ticket_id}", response_class=HTMLResponse)
    def ticket(request: Request, ticket_id: str, tab: str = "all") -> HTMLResponse:
        """One ticket: its thread, classification, the action it allows and its run."""
        found, run = sync.execute(store.get(ticket_id))
        return page(request, tab, found, run)

    @router.post("/admin/tickets/{ticket_id}/decision")
    def decision(
        ticket_id: str,
        outcome: Annotated[Literal["closed", "open", "reject"], Form()],
        admin: Admin,
        reply: Annotated[str, Form()] = "",
    ) -> RedirectResponse:
        """Send the edited reply and close or keep the ticket open, or reject the draft."""
        if outcome != "reject" and not reply.strip():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The reply can't be empty")
        decide.execute(ticket_id, outcome, reply.strip(), admin.strip())
        return _back(ticket_id)

    @router.post("/admin/tickets/{ticket_id}/reply")
    def reply(
        ticket_id: str, admin: Admin, body: Annotated[str, Form(min_length=1)]
    ) -> RedirectResponse:
        """Add the admin's reply to the thread; the ticket is then open."""
        now = clock.now()
        note = Message(Author.ADMIN, admin.strip(), body.strip(), now)
        found = store.get(ticket_id)
        store.fire(ticket_id, TicketEvent.ADMIN_REPLY, found.status, now, note)
        return _back(ticket_id)

    @router.post("/admin/tickets/{ticket_id}/close")
    def close(ticket_id: str) -> RedirectResponse:
        """Close a ticket that has been answered."""
        now = clock.now()
        found = store.get(ticket_id)
        note = Message(Author.SYSTEM, "", "Ticket closed.", now)
        store.fire(ticket_id, TicketEvent.CLOSE, found.status, now, note)
        return _back(ticket_id)

    return router


def _back(ticket_id: str) -> RedirectResponse:
    """Go back to the ticket's page after an action."""
    return RedirectResponse(f"/admin/tickets/{ticket_id}", status.HTTP_303_SEE_OTHER)


def _refreshes(selected: Ticket | None, waiting: bool, tickets: list[Ticket]) -> bool:
    """Whether the page reloads itself every two seconds.

    A list refreshes while any ticket is in flight. A ticket refreshes while its run works,
    but not while it shows the editable draft, which a reload would wipe.
    """
    if selected is None:
        return any(t.status in IN_FLIGHT for t in tickets)
    return selected.status in IN_FLIGHT and not waiting


def _review(run: RunSnapshot | None) -> JsonObject | None:
    """What the review asked with: the waiting request's payload, or the decided one's."""
    if run is None:
        return None
    if run.approval_payload is not None:
        return run.approval_payload
    approvals = run.detail.get("approvals")
    if isinstance(approvals, list) and approvals:
        return _as_object(approvals[-1], "payload")
    return None


def _result_classification(run: RunSnapshot | None) -> JsonObject | None:
    """The classification in the run's result, for a ticket answered without a review."""
    return None if run is None else _as_object(run.detail.get("result"), "classification")


def _as_object(value: JsonValue, key: str) -> JsonObject | None:
    """`value[key]` when `value` is an object and that is an object too."""
    return _object(value, key) if isinstance(value, dict) else None


def _object(value: JsonObject | None, key: str) -> JsonObject | None:
    """`value[key]` when it is an object."""
    found = None if value is None else value.get(key)
    return found if isinstance(found, dict) else None


def _text(value: JsonObject | None, key: str) -> str | None:
    """`value[key]` when it is a string."""
    found = None if value is None else value.get(key)
    return found if isinstance(found, str) else None
