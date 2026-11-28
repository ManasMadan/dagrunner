"""The customer's pages: sign in with a name, submit tickets and read their threads."""

from typing import Annotated
from urllib.parse import quote, unquote

from fastapi import APIRouter, Cookie, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from core.clock import Clock
from helpdesk.dto.message_dto import Message
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.enums.author import Author
from helpdesk.enums.ticket_status import TicketStatus
from helpdesk.errors.ticket_not_found_error import TicketNotFound
from helpdesk.protocols.submit_ticket_protocol import TicketSubmitter
from helpdesk.protocols.sync_ticket_protocol import TicketSyncer
from helpdesk.protocols.tickets_protocol import Tickets

COOKIE = "customer"
# The sample tickets the form offers, one per path through the workflow.
SAMPLES = {
    "question": (
        "Product question",
        "How do I export my data?",
        "I need all my projects as CSV for our audit.",
    ),
    "billing": ("Billing", "Refund", "I was charged twice for November."),
    "outage": (
        "Outage (high)",
        "Site is down",
        "Every page returns a 500 error since 9am, the whole team is blocked.",
    ),
    "security": (
        "Security (high)",
        "Possible account breach",
        "I got a login alert from a country I've never been to.",
    ),
    "api": ("API question", "Where do I get an API key?", "Want to connect our CI."),
}


def _customer(cookie: Annotated[str | None, Cookie(alias=COOKIE)] = None) -> str | None:
    """The signed-in name. A cookie holds Latin-1 only, so the name is kept percent-encoded."""
    return None if cookie is None else unquote(cookie)


type Customer = Annotated[str | None, Depends(_customer)]


def customer_router(
    store: Tickets,
    submit: TicketSubmitter,
    sync: TicketSyncer,
    clock: Clock,
    templates: Jinja2Templates,
) -> APIRouter:
    """Build the customer's pages. The name in a cookie is the only identity: this is a demo."""
    router = APIRouter()

    def page(
        request: Request, customer: str, selected: Ticket | None, sample: str | None
    ) -> HTMLResponse:
        """The customer's list of tickets beside one ticket, or beside the submit form."""
        tickets = sync.live(store.list(customer))
        return templates.TemplateResponse(
            request,
            "customer.html",
            {
                "customer": customer,
                "tickets": tickets,
                "ticket": selected,
                "samples": SAMPLES,
                "sample": SAMPLES.get(sample or ""),
                "refresh": selected is not None and selected.status == TicketStatus.RECEIVED,
            },
        )

    @router.get("/", response_class=HTMLResponse)
    def home(request: Request, customer: Customer = None) -> HTMLResponse:
        """Ask for a name."""
        return templates.TemplateResponse(request, "home.html", {"customer": customer or ""})

    @router.post("/")
    def sign_in(name: Annotated[str, Form(min_length=1, max_length=60)]) -> Response:
        """Keep the name in a cookie and go to the customer's tickets."""
        response = RedirectResponse("/tickets", status.HTTP_303_SEE_OTHER)
        response.set_cookie(COOKIE, quote(name.strip()), samesite="lax")
        return response

    @router.get("/tickets", response_class=HTMLResponse)
    def tickets(request: Request, customer: Customer = None, sample: str | None = None) -> Response:
        """The customer's tickets and the submit form, filled from a sample when one is asked."""
        if not customer:
            return RedirectResponse("/", status.HTTP_303_SEE_OTHER)
        return page(request, customer, None, sample)

    @router.post("/tickets")
    def submit_ticket(
        subject: Annotated[str, Form(min_length=1, max_length=120)],
        description: Annotated[str, Form(min_length=1, max_length=2000)],
        customer: Customer = None,
    ) -> Response:
        """Submit a ticket and show it."""
        if not customer:
            return RedirectResponse("/", status.HTTP_303_SEE_OTHER)
        ticket = submit.execute(customer, subject.strip(), description.strip())
        return RedirectResponse(f"/tickets/{ticket.id}", status.HTTP_303_SEE_OTHER)

    @router.get("/tickets/{ticket_id}", response_class=HTMLResponse)
    def ticket(request: Request, ticket_id: str, customer: Customer = None) -> Response:
        """One of the customer's tickets; another customer's is not found."""
        if not customer:
            return RedirectResponse("/", status.HTTP_303_SEE_OTHER)
        found, _ = sync.execute(_own(store, ticket_id, customer))
        return page(request, customer, found, None)

    @router.post("/tickets/{ticket_id}/reply")
    def reply(
        ticket_id: str,
        body: Annotated[str, Form(min_length=1, max_length=2000)],
        customer: Customer = None,
    ) -> Response:
        """Add the customer's reply to a live ticket, and let its run see it at once."""
        if not customer:
            return RedirectResponse("/", status.HTTP_303_SEE_OTHER)
        _own(store, ticket_id, customer)
        message = Message(Author.CUSTOMER, customer, body.strip(), clock.now())
        sync.execute(store.add_message(ticket_id, message))
        return RedirectResponse(f"/tickets/{ticket_id}", status.HTTP_303_SEE_OTHER)

    return router


def _own(store: Tickets, ticket_id: str, customer: str) -> Ticket:
    """The customer's own ticket; another customer's is not found."""
    found = store.get(ticket_id)
    if found.customer != customer:
        raise TicketNotFound(ticket_id)
    return found
