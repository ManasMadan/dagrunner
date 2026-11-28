import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Literal

import pytest

from core.statemachine import InvalidTransition
from helpdesk import (
    ActionOutcome,
    Author,
    DeliveryRequest,
    Message,
    TicketEvent,
    TicketFinished,
    TicketNotFound,
    TicketStatus,
)
from helpdesk.helpdesk_module import open_store
from helpdesk.repositories.ticket_repository import TicketRepository
from helpdesk.tests.conftest import AT

LATER = AT + timedelta(minutes=1)


def ack(ticket_id: str = "T-1001") -> DeliveryRequest:
    return DeliveryRequest(ticket_id, "acknowledgement", "Got it.", None, None)


def reply(resolution: str, by: str | None = "sam") -> DeliveryRequest:
    assert resolution in ("answered", "open", "closed")
    return DeliveryRequest("T-1001", "reply", "Here you go.", resolution, by)


def test_a_new_ticket_is_received_with_the_customers_message(store: TicketRepository) -> None:
    """Creating a ticket numbers it from T-1001 and starts its thread with what was sent."""
    ticket = store.create("ana", "Refund", "Charged twice", AT)
    assert (ticket.id, ticket.status, ticket.run_id) == ("T-1001", TicketStatus.RECEIVED, None)
    assert ticket.messages == (Message(Author.CUSTOMER, "ana", "Refund\n\nCharged twice", AT),)
    assert store.create("bo", "Hi", "There", AT).id == "T-1002"
    assert store.get("T-1001") == ticket


def test_list_is_newest_first_and_can_be_one_customers(store: TicketRepository) -> None:
    """Every ticket, newest first, or only one customer's."""
    store.create("ana", "a", "a", AT)
    store.create("bo", "b", "b", AT)
    store.create("ana", "c", "c", AT)
    assert [t.id for t in store.list()] == ["T-1003", "T-1002", "T-1001"]
    assert [t.id for t in store.list("ana")] == ["T-1003", "T-1001"]


def test_an_unknown_ticket_is_not_found(store: TicketRepository) -> None:
    """Reading a ticket that does not exist raises TicketNotFound."""
    with pytest.raises(TicketNotFound, match="no ticket T-9"):
        store.get("T-9")


def test_set_run_records_the_run(store: TicketRepository) -> None:
    """The run ID and the time are kept."""
    store.create("ana", "a", "a", AT)
    ticket = store.set_run("T-1001", "run-1", LATER)
    assert (ticket.run_id, ticket.updated_at) == ("run-1", LATER)


def test_fire_moves_the_ticket_and_adds_the_note(store: TicketRepository) -> None:
    """A permitted event moves the ticket and appends the note in the same step."""
    store.create("ana", "a", "a", AT)
    note = Message(Author.SYSTEM, "", "closed", LATER)
    ticket = store.fire("T-1001", TicketEvent.REJECT, TicketStatus.RECEIVED, LATER, note)
    assert ticket.status == TicketStatus.CLOSED
    assert ticket.messages[-1] == note


def test_fire_on_a_ticket_that_moved_on_changes_nothing(store: TicketRepository) -> None:
    """Losing the race to another event drops this one."""
    store.create("ana", "a", "a", AT)
    store.fire("T-1001", TicketEvent.AWAIT_REVIEW, TicketStatus.RECEIVED, AT)
    again = store.fire("T-1001", TicketEvent.AWAIT_REVIEW, TicketStatus.RECEIVED, LATER)
    assert (again.status, again.updated_at) == (TicketStatus.AWAITING_REVIEW, AT)


def test_fire_refuses_an_event_the_machine_does_not_permit(store: TicketRepository) -> None:
    """Closing a ticket that has not failed raises InvalidTransition and stores nothing."""
    store.create("ana", "a", "a", AT)
    note = Message(Author.SYSTEM, "", "x", AT)
    with pytest.raises(InvalidTransition):
        store.fire("T-1001", TicketEvent.CLOSE_FAILED, TicketStatus.RECEIVED, AT, note)
    assert len(store.get("T-1001").messages) == 1


def test_an_acknowledgement_adds_an_assistant_message_and_keeps_the_status(
    store: TicketRepository,
) -> None:
    """The acknowledgement lands in the thread; the ticket is still received."""
    store.create("ana", "a", "a", AT)
    delivery, duplicate = store.deliver("r1:acknowledge", ack(), LATER)
    assert (delivery.key, delivery.ticket_id, delivery.received_at, duplicate) == (
        "r1:acknowledge",
        "T-1001",
        LATER,
        False,
    )
    ticket = store.get("T-1001")
    assert ticket.status == TicketStatus.RECEIVED
    assert ticket.messages[-1] == Message(Author.ASSISTANT, "", "Got it.", LATER, True)


@pytest.mark.parametrize(
    ("resolution", "by", "status", "author", "name"),
    [
        ("answered", None, TicketStatus.ANSWERED, Author.ASSISTANT, ""),
        ("open", "sam", TicketStatus.OPEN, Author.ADMIN, "sam"),
        ("open", None, TicketStatus.OPEN, Author.ASSISTANT, ""),
    ],
)
def test_a_reply_moves_the_ticket_by_its_resolution(
    store: TicketRepository,
    resolution: str,
    by: str | None,
    status: TicketStatus,
    author: Author,
    name: str,
) -> None:
    """A reply nobody decided is the assistant's; a decided one is the admin's, by name."""
    store.create("ana", "a", "a", AT)
    store.deliver("r1:send", reply(resolution, by), LATER)
    ticket = store.get("T-1001")
    assert ticket.status == status
    assert ticket.messages[-1] == Message(author, name, "Here you go.", LATER)


@pytest.mark.parametrize(
    ("outcome", "reference", "by", "note"),
    [
        ("done", "d-1", "sam", "Refund issued, reference d-1."),
        ("declined", None, "sam", "Refund declined by sam."),
        ("declined", None, None, "Refund declined."),
    ],
)
def test_an_action_delivery_adds_its_note_and_keeps_the_status(
    store: TicketRepository,
    outcome: Literal["done", "declined"],
    reference: str | None,
    by: str | None,
    note: str,
) -> None:
    """A tool's outcome is one system note, worded for done or declined, and the ticket stays
    where it was."""
    store.create("ana", "a", "a", AT)
    action = ActionOutcome("issue_refund", "refund", outcome, reference)
    request = DeliveryRequest("T-1001", "action", None, None, by, action)
    store.deliver("r1:tool:1:issue_refund", request, LATER)
    ticket = store.get("T-1001")
    assert ticket.status == TicketStatus.RECEIVED
    assert ticket.messages[1:] == (Message(Author.SYSTEM, "", note, LATER),)
    assert ticket.thread() == [{"author": "customer", "body": "a\n\na"}]


def test_a_reply_with_no_text_only_moves_the_ticket(store: TicketRepository) -> None:
    """Keep open with an empty box adds no message."""
    store.create("ana", "a", "a", AT)
    store.deliver("r1:act:1", DeliveryRequest("T-1001", "reply", None, "open", "sam"), AT)
    ticket = store.get("T-1001")
    assert (ticket.status, len(ticket.messages)) == (TicketStatus.OPEN, 1)


def test_a_message_lands_only_on_a_live_ticket(store: TicketRepository) -> None:
    """A customer reply is added to a live ticket and refused on a closed one."""
    store.create("ana", "a", "a", AT)
    message = Message(Author.CUSTOMER, "ana", "More", LATER)
    ticket = store.add_message("T-1001", message)
    assert (ticket.messages[-1], ticket.updated_at) == (message, LATER)
    store.deliver("r1:act:1", reply("closed"), AT)
    with pytest.raises(TicketFinished):
        store.add_message("T-1001", message)


def test_a_repeated_key_is_a_duplicate_and_changes_nothing(store: TicketRepository) -> None:
    """The second delivery with a key returns the first and adds no message."""
    store.create("ana", "a", "a", AT)
    first, _ = store.deliver("r1:send", reply("closed"), AT)
    again, duplicate = store.deliver("r1:send", reply("open"), LATER)
    assert (again, duplicate) == (first, True)
    ticket = store.get("T-1001")
    assert (ticket.status, len(ticket.messages)) == (TicketStatus.CLOSED, 3)


def test_a_delivery_to_an_unknown_ticket_is_not_found(store: TicketRepository) -> None:
    """Nothing is stored for a ticket that does not exist, so a retry can still land later."""
    with pytest.raises(TicketNotFound):
        store.deliver("r1:acknowledge", ack("T-9"), AT)


def test_a_reply_the_status_refuses_stores_nothing(store: TicketRepository) -> None:
    """A reply to a closed ticket raises, and the key stays unused."""
    store.create("ana", "a", "a", AT)
    store.deliver("r1:send", reply("closed"), AT)
    with pytest.raises(InvalidTransition):
        store.deliver("r2:send", reply("open"), AT)
    assert len(store.get("T-1001").messages) == 3


def test_tickets_survive_reopening_the_file(tmp_path: Path) -> None:
    """The file outlives the store, keys included."""
    first = open_store(tmp_path / "h.sqlite3")
    first.create("ana", "a", "a", AT)
    delivery, _ = first.deliver("r1:acknowledge", ack(), AT)
    first.close()
    second = open_store(tmp_path / "h.sqlite3")
    try:
        assert second.deliver("r1:acknowledge", ack(), LATER) == (delivery, True)
    finally:
        second.close()


def test_concurrent_deliveries_of_one_key_apply_once(store: TicketRepository) -> None:
    """Eight threads deliver the same key at once; one applies it."""
    store.create("ana", "a", "a", AT)
    barrier = threading.Barrier(8)

    def deliver(_: int) -> bool:
        barrier.wait()
        return store.deliver("r1:send", reply("closed"), AT)[1]

    with ThreadPoolExecutor(8) as pool:
        duplicates = list(pool.map(deliver, range(8)))
    assert duplicates.count(False) == 1
    assert len(store.get("T-1001").messages) == 3
