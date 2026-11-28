"""Carrying out an admin's click on a ticket's paused run."""

from core.types import JsonObject
from helpdesk.dto.proposal_dto import Proposal
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.dto.tool_request_dto import ToolRequest
from helpdesk.errors.no_run_error import NoRun
from helpdesk.errors.ticket_changed_error import TicketChanged
from helpdesk.protocols.decide_ticket_protocol import Button
from helpdesk.protocols.platform_protocol import Platform
from helpdesk.protocols.tickets_protocol import Tickets

# Whether each reply button closes the ticket.
CLOSES: dict[Button, bool] = {"send": False, "send_close": True, "close": True}


class DecideTicket:
    """Turns a button into the pause's response and approves the paused run with it.

    Every button approves at the platform; what the admin chose travels in the response. At a
    tool pause that is `tool_decision`, at the reply pause `decision`. A click is carried out
    only when the run still waits at the pause the admin saw: the same turn, the same kind of
    pause, the same tool, and no customer message since. Anything else is refused, so the admin
    never approves a refund they did not see.
    """

    def __init__(self, store: Tickets, platform: Platform) -> None:
        """Take the store and the platform."""
        self._store = store
        self._platform = platform

    def execute(
        self, ticket_id: str, turn: int, tool: str, do: Button, reply: str, admin: str
    ) -> None:
        """Resume the run with the response the button stands for."""
        ticket = self._store.get(ticket_id)
        if ticket.run_id is None:
            raise NoRun(ticket_id)
        run = self._platform.run(ticket.run_id)
        pause = run.pause
        if run.state != "awaiting_approval" or pause is None or not _current(ticket, pause, turn):
            raise TicketChanged
        response = _response(ticket, pause, tool, do, reply)
        self._platform.decide(ticket.run_id, "approve", admin, response)


def _current(ticket: Ticket, pause: Proposal | ToolRequest, turn: int) -> bool:
    """Whether the admin saw this pause's turn and no customer message has come in since."""
    return pause.turn == turn and ticket.customer_messages <= pause.customer_messages


def _response(
    ticket: Ticket, pause: Proposal | ToolRequest, tool: str, do: Button, reply: str
) -> JsonObject:
    """The response for the pressed button, if it belongs to the card the pause shows."""
    if isinstance(pause, ToolRequest):
        if do not in ("approve_tool", "reject_tool") or tool != pause.action.tool:
            raise TicketChanged
        return {"type": "tool_decision", "approve": do == "approve_tool"}
    if do not in CLOSES:
        raise TicketChanged
    text = reply.strip() or None
    return {
        "type": "decision",
        "thread": ticket.thread(),
        "reply": None if do == "close" else text,
        "close": CLOSES[do],
    }
