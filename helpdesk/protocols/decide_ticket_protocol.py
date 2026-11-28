"""The operation that carries out an admin's click on a ticket's paused run."""

from typing import Literal, Protocol

# The buttons of the two cards, by the value each posts as `do`: the tool card's two, and the
# reply card's three.
type Button = Literal["approve_tool", "reject_tool", "send", "send_close", "close"]


class TicketDecider(Protocol):
    """Sends the admin's decision to the ticket's paused run."""

    def execute(
        self, ticket_id: str, turn: int, tool: str, do: Button, reply: str, admin: str
    ) -> None:
        """Resume the run with the decision the button stands for."""
        ...
