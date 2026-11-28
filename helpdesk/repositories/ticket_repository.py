"""Tickets, their threads and the deliveries applied to them, in the helpdesk's SQLite file."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from helpdesk.dto.delivery_dto import Delivery
from helpdesk.dto.delivery_request_dto import DeliveryRequest, Resolution
from helpdesk.dto.message_dto import Message
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.enums.author import Author
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.enums.ticket_status import TicketStatus
from helpdesk.errors.ticket_not_found_error import TicketNotFound
from helpdesk.machines.ticket_machine import TICKET_MACHINE
from helpdesk.models.message_model import MessageModel
from helpdesk.models.ticket_delivery_model import TicketDeliveryModel
from helpdesk.models.ticket_model import TicketModel

# The first ticket is T-1001, so IDs look like a helpdesk's from the start.
FIRST_TICKET_NUMBER = 1001

DELIVER_EVENT: dict[Resolution, TicketEvent] = {
    "answered": TicketEvent.DELIVER_ANSWERED,
    "open": TicketEvent.DELIVER_OPEN,
    "closed": TicketEvent.DELIVER_CLOSED,
}


class TicketRepository:
    """Tickets in one SQLite file.

    Each call opens its own session, because the web server calls in from several threads. The
    engine begins every transaction with `BEGIN IMMEDIATE` (see `helpdesk_module.open_store`),
    so a read and the write that depends on it are one locked step.
    """

    def __init__(self, engine: Engine) -> None:
        """Keep the engine, and a session factory on it."""
        self._engine = engine
        self._sessions = sessionmaker(engine)

    def close(self) -> None:
        """Close the engine's pooled connections to the file."""
        self._engine.dispose()

    def create(self, customer: str, subject: str, description: str, at: datetime) -> Ticket:
        """Store a new ticket in `received`, with the customer's message as its thread."""
        with self._sessions.begin() as session:
            count = session.scalar(select(func.count()).select_from(TicketModel)) or 0
            row = TicketModel(
                id=f"T-{FIRST_TICKET_NUMBER + count}",
                customer=customer,
                subject=subject,
                description=description,
                status=TICKET_MACHINE.initial,
                run_id=None,
                created_at=at.isoformat(),
                updated_at=at.isoformat(),
            )
            session.add(row)
            body = f"{subject}\n\n{description}"
            session.add(_message_row(row.id, Message(Author.CUSTOMER, customer, body, at)))
            session.flush()
            return _ticket(session, row)

    def get(self, ticket_id: str) -> Ticket:
        """Return the ticket with its thread, or raise `TicketNotFound`."""
        with self._sessions() as session:
            return _ticket(session, _row(session, ticket_id))

    def list(self, customer: str | None = None) -> list[Ticket]:
        """Return every ticket, or one customer's, newest first."""
        query = select(TicketModel).order_by(TicketModel.seq.desc())
        if customer is not None:
            query = query.where(TicketModel.customer == customer)
        with self._sessions() as session:
            return [_ticket(session, row) for row in session.scalars(query)]

    def set_run(self, ticket_id: str, run_id: str, at: datetime) -> Ticket:
        """Record the run the ticket was submitted as."""
        with self._sessions.begin() as session:
            row = _row(session, ticket_id)
            row.run_id = run_id
            row.updated_at = at.isoformat()
            return _ticket(session, row)

    def fire(
        self,
        ticket_id: str,
        event: TicketEvent,
        expected: TicketStatus,
        at: datetime,
        note: Message | None = None,
    ) -> Ticket:
        """Fire `event` on a ticket that is still in `expected`, adding `note` to its thread.

        A ticket that has moved on since the caller read it is returned as it is: someone else
        fired first, and their event wins. An event the machine does not permit from `expected`
        raises `InvalidTransition`.
        """
        with self._sessions.begin() as session:
            row = _row(session, ticket_id)
            if row.status != expected:
                return _ticket(session, row)
            row.status = TICKET_MACHINE.target(event, expected)
            row.updated_at = at.isoformat()
            if note is not None:
                session.add(_message_row(ticket_id, note))
            session.flush()
            return _ticket(session, row)

    def deliver(self, key: str, request: DeliveryRequest, at: datetime) -> tuple[Delivery, bool]:
        """Apply a delivery once per key; return it, and whether it was a duplicate.

        The lookup of the key, the message, the status change and the record of the key are one
        transaction, so a crash part way leaves nothing behind and the retry applies it whole.
        An unknown ticket raises `TicketNotFound`; a reply the ticket's status does not permit
        raises `InvalidTransition`, and nothing is stored.
        """
        with self._sessions.begin() as session:
            seen = session.get(TicketDeliveryModel, key)
            if seen is not None:
                return _delivery(seen), True
            row = _row(session, request.ticket_id)
            if request.kind == "reply" and request.resolution is not None:
                current = TicketStatus(row.status)
                row.status = TICKET_MACHINE.target(DELIVER_EVENT[request.resolution], current)
                row.updated_at = at.isoformat()
            session.add(_message_row(row.id, _delivered_message(request, at)))
            record = TicketDeliveryModel(
                key=key,
                id=str(uuid.uuid7()),
                ticket_id=row.id,
                kind=request.kind,
                received_at=at.isoformat(),
            )
            session.add(record)
            return _delivery(record), False


def _delivered_message(request: DeliveryRequest, at: datetime) -> Message:
    """The thread message a delivery adds: the assistant's for an acknowledgement or an
    automatic answer, the approving admin's otherwise."""
    if request.kind == "acknowledgement" or request.resolution == "answered":
        return Message(Author.ASSISTANT, "", request.body, at)
    return Message(Author.ADMIN, request.decided_by or "", request.body, at)


def _row(session: Session, ticket_id: str) -> TicketModel:
    """The ticket's row, or `TicketNotFound`."""
    row = session.scalars(select(TicketModel).where(TicketModel.id == ticket_id)).first()
    if row is None:
        raise TicketNotFound(ticket_id)
    return row


def _message_row(ticket_id: str, message: Message) -> MessageModel:
    """A row for a message on the ticket's thread."""
    return MessageModel(
        ticket_id=ticket_id,
        author=message.author,
        name=message.name,
        body=message.body,
        at=message.at.isoformat(),
    )


def _ticket(session: Session, row: TicketModel) -> Ticket:
    """Turn a row and its thread into a ticket."""
    messages: Sequence[MessageModel] = session.scalars(
        select(MessageModel).where(MessageModel.ticket_id == row.id).order_by(MessageModel.seq)
    ).all()
    return Ticket(
        id=row.id,
        customer=row.customer,
        subject=row.subject,
        description=row.description,
        status=TicketStatus(row.status),
        run_id=row.run_id,
        created_at=datetime.fromisoformat(row.created_at),
        updated_at=datetime.fromisoformat(row.updated_at),
        messages=tuple(
            Message(Author(m.author), m.name, m.body, datetime.fromisoformat(m.at))
            for m in messages
        ),
    )


def _delivery(row: TicketDeliveryModel) -> Delivery:
    """Turn a row into a delivery."""
    return Delivery(row.id, row.key, row.ticket_id, datetime.fromisoformat(row.received_at))
