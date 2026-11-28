"""The admin's pages: the queues, one ticket with its run, and the decisions on it."""

from typing import Annotated

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from core.clock import Clock
from core.statemachine import InvalidTransition
from core.types import JsonValue
from helpdesk.dto.message_dto import Message
from helpdesk.dto.proposal_dto import Proposal
from helpdesk.dto.run_snapshot_dto import RunSnapshot
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.dto.tool_request_dto import ToolRequest
from helpdesk.enums.author import Author
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.enums.ticket_status import TicketStatus
from helpdesk.errors.invalid_form_error import InvalidForm
from helpdesk.errors.no_run_error import NoRun
from helpdesk.errors.platform_unavailable_error import PlatformUnavailable
from helpdesk.errors.ticket_changed_error import TicketChanged
from helpdesk.machines.ticket_machine import LIVE
from helpdesk.protocols.decide_ticket_protocol import Button, TicketDecider
from helpdesk.protocols.retry_ticket_protocol import TicketRetrier
from helpdesk.protocols.sync_ticket_protocol import TicketSyncer
from helpdesk.protocols.tickets_protocol import Tickets

# The tabs of the admin page: a key, a label and the statuses it lists (None lists every one).
TABS: tuple[tuple[str, str, frozenset[TicketStatus] | None], ...] = (
    ("approval", "Needs approval", frozenset({TicketStatus.AWAITING_APPROVAL})),
    ("review", "Needs reply", frozenset({TicketStatus.AWAITING_REVIEW})),
    ("open", "Waiting on customer", frozenset({TicketStatus.OPEN})),
    ("auto", "Answered automatically", frozenset({TicketStatus.ANSWERED})),
    ("closed", "Closed", frozenset({TicketStatus.CLOSED})),
    ("failed", "Failed", frozenset({TicketStatus.FAILED})),
    ("all", "All", None),
)
# The errors a click on the ticket page can be refused with, and the status of the page that
# shows the refusal.
REFUSALS: dict[type[Exception], int] = {
    InvalidForm: status.HTTP_422_UNPROCESSABLE_CONTENT,
    NoRun: status.HTTP_409_CONFLICT,
    TicketChanged: status.HTTP_409_CONFLICT,
    InvalidTransition: status.HTTP_409_CONFLICT,
    PlatformUnavailable: status.HTTP_503_SERVICE_UNAVAILABLE,
}
# The buttons by the value each posts as `do`.
BUTTONS: dict[str, Button] = {
    b: b for b in ("approve_tool", "reject_tool", "send", "send_close", "close")
}
MAX_ADMIN = 60
MAX_REPLY = 2000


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
        request: Request,
        tab: str,
        selected: Ticket | None,
        run: RunSnapshot | None,
        refusal: tuple[Exception, dict[str, str]] | None = None,
    ) -> HTMLResponse:
        """The tabs and the list of one tab, beside one ticket when one is open. A refused
        click shows the same page with the reason and what the admin typed, under its status."""
        tickets = sync.live(store.list())
        key, _, statuses = next((t for t in TABS if t[0] == tab), TABS[0])
        live = selected is not None and selected.status in LIVE
        pause = run.pause if run is not None and live else None
        working = live and pause is None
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
                "tool": pause if isinstance(pause, ToolRequest) else None,
                "proposal": pause if isinstance(pause, Proposal) else None,
                "working": working,
                "classification": _classification(run),
                "error": None if refusal is None else _reason(refusal[0]),
                "typed": {} if refusal is None else refusal[1],
                # A list reloads while a new ticket is being read; a ticket while its run works,
                # never while it shows a form or a refusal, which a reload would wipe.
                "refresh": refusal is None
                and (
                    working
                    if selected is not None
                    else any(t.status == TicketStatus.RECEIVED for t in tickets)
                ),
            },
            status_code=status.HTTP_200_OK if refusal is None else REFUSALS[type(refusal[0])],
        )

    def refused(
        request: Request, ticket_id: str, error: Exception, typed: dict[str, str]
    ) -> HTMLResponse:
        """The ticket's page again, with why the click was refused and what was typed."""
        found, run = sync.execute(store.get(ticket_id))
        return page(request, "all", found, run, (error, typed))

    @router.get("/admin", response_class=HTMLResponse)
    def queues(request: Request, tab: str = TABS[0][0]) -> HTMLResponse:
        """The admin's queues."""
        return page(request, tab, None, None)

    @router.get("/admin/tickets/{ticket_id}", response_class=HTMLResponse)
    def ticket(request: Request, ticket_id: str, tab: str = "all") -> HTMLResponse:
        """One ticket: its thread, classification, the decision it waits for and its run."""
        found, run = sync.execute(store.get(ticket_id))
        return page(request, tab, found, run)

    @router.post("/admin/tickets/{ticket_id}/decision", response_class=HTMLResponse)
    def decision(
        request: Request,
        ticket_id: str,
        turn: Annotated[str, Form()] = "",
        tool: Annotated[str, Form()] = "",
        do: Annotated[str, Form()] = "",
        reply: Annotated[str, Form()] = "",
        admin: Annotated[str, Form()] = "",
    ) -> Response:
        """Resume the paused run with what the pressed button stands for.

        The fields are taken as they come and checked here, so a refusal of any kind, a bad
        field included, shows the ticket's page with the reason and the typed reply kept.
        """
        try:
            checked_turn, button = _checked(turn, do, reply, admin)
            decide.execute(ticket_id, checked_turn, tool, button, reply, admin.strip())
        except tuple(REFUSALS) as error:
            return refused(request, ticket_id, error, {"reply": reply, "admin": admin})
        return _back(ticket_id)

    @router.post("/admin/tickets/{ticket_id}/retry", response_class=HTMLResponse)
    def retry_ticket(request: Request, ticket_id: str) -> Response:
        """Replay a failed ticket's run."""
        try:
            retry.execute(ticket_id)
        except tuple(REFUSALS) as error:
            return refused(request, ticket_id, error, {})
        return _back(ticket_id)

    @router.post("/admin/tickets/{ticket_id}/close", response_class=HTMLResponse)
    def close(request: Request, ticket_id: str) -> Response:
        """Close a failed ticket; its run stays failed."""
        now = clock.now()
        found = store.get(ticket_id)
        note = Message(Author.SYSTEM, "", "Ticket closed.", now)
        try:
            store.fire(ticket_id, TicketEvent.CLOSE_FAILED, found.status, now, note)
        except tuple(REFUSALS) as error:
            return refused(request, ticket_id, error, {})
        return _back(ticket_id)

    return router


def _checked(turn: str, do: str, reply: str, admin: str) -> tuple[int, Button]:
    """The turn and the button, once every field is one the helpdesk can take."""
    if not admin.strip():
        raise InvalidForm("Enter your name before you click")
    if len(admin.strip()) > MAX_ADMIN:
        raise InvalidForm(f"Your name can be at most {MAX_ADMIN} characters")
    if len(reply) > MAX_REPLY:
        raise InvalidForm(f"The reply can be at most {MAX_REPLY} characters")
    button = BUTTONS.get(do)
    if not (turn.isascii() and turn.isdigit()) or button is None:
        raise InvalidForm("That click was not understood; try again")
    return int(turn), button


def _reason(error: Exception) -> str:
    """Why a click was refused, in the admin's words: a status the ticket has left is the same
    as a page that is out of date."""
    return str(TicketChanged() if isinstance(error, InvalidTransition) else error)


def _back(ticket_id: str) -> RedirectResponse:
    """Go back to the ticket's page after an action."""
    return RedirectResponse(f"/admin/tickets/{ticket_id}", status.HTTP_303_SEE_OTHER)


def _classification(run: RunSnapshot | None) -> JsonValue:
    """The ticket's classification: from the waiting pause, the last decided one, or the
    finished run's result."""
    if run is None:
        return None
    if run.pause is not None:
        return run.pause.classification
    approvals = run.detail.get("approvals")
    if isinstance(approvals, list) and approvals:
        return _field(_field(approvals[-1], "payload"), "classification")
    return _field(run.detail.get("result"), "classification")


def _field(value: JsonValue, key: str) -> JsonValue:
    """`value[key]` when `value` is an object, else None."""
    return value.get(key) if isinstance(value, dict) else None
