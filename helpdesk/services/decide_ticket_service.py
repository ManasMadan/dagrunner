"""Carrying out an admin's click on a ticket's paused run."""

from core.types import JsonObject, JsonValue
from helpdesk.dto.proposal_dto import Proposal
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.errors.draft_unchanged_error import DraftUnchanged
from helpdesk.errors.no_action_proposed_error import NoActionProposed
from helpdesk.errors.no_run_error import NoRun
from helpdesk.errors.ticket_changed_error import TicketChanged
from helpdesk.protocols.decide_ticket_protocol import Button
from helpdesk.protocols.platform_protocol import Platform
from helpdesk.protocols.tickets_protocol import Tickets

# What each button decides about the proposed action, and whether it closes the ticket.
BUTTONS: dict[Button, tuple[str | None, bool]] = {
    "approve_close": ("approve", True),
    "approve": ("approve", False),
    "reject_close": ("reject", True),
    "reject": ("reject", False),
    "send": (None, False),
    "send_close": (None, True),
    "close": (None, True),
}


class DecideTicket:
    """Turns a button into the review's decision and approves the paused run with it.

    Every button approves at the platform; what the admin chose travels in the response. The
    ticket's status follows when the run delivers. A click made on a page the run has moved on
    from is refused, so the admin never decides on a proposal they did not see.
    """

    def __init__(self, store: Tickets, platform: Platform) -> None:
        """Take the store and the platform."""
        self._store = store
        self._platform = platform

    def execute(self, ticket_id: str, turn: int, do: Button, reply: str, admin: str) -> None:
        """Resume the run with the decision the button stands for."""
        ticket = self._store.get(ticket_id)
        if ticket.run_id is None:
            raise NoRun(ticket_id)
        run = self._platform.run(ticket.run_id)
        proposal = run.proposal
        if (
            run.state != "awaiting_approval"
            or proposal is None
            or not _current(ticket, proposal, turn)
        ):
            raise TicketChanged
        action, close = BUTTONS[do]
        text = reply.strip() or None
        if action is not None:
            _check_action(proposal, action, text)
        response: JsonObject = {
            "type": "decision",
            "thread": ticket.thread(),
            "reply": None if do == "close" else text,
            "action": action,
            "close": close,
        }
        self._platform.decide(ticket.run_id, "approve", admin, response)


def _current(ticket: Ticket, proposal: Proposal, turn: int) -> bool:
    """Whether the admin saw this proposal and no customer message has come in since."""
    return proposal.turn == turn and ticket.customer_messages <= proposal.customer_messages


def _check_action(proposal: Proposal, action: JsonValue, text: str | None) -> None:
    """An approve or reject needs a proposed action, and a reject must not send the draft that
    was written for approving it."""
    if proposal.action is None:
        raise NoActionProposed
    draft = (proposal.draft or "").strip()
    if action == "reject" and text is not None and text == draft:
        raise DraftUnchanged(proposal.action.label)
