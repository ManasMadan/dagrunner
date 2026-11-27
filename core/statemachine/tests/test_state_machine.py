import copy
import pickle
from enum import StrEnum
from typing import Protocol

import pytest

from core.statemachine import (
    InvalidMachineDefinition,
    InvalidTransition,
    StateMachine,
    StateMachineError,
    Transition,
)


class Door(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    LOCKED = "locked"


class Gate(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class Ev(StrEnum):
    SHUT = "shut"
    OPEN = "open"
    LOCK = "lock"


def door() -> StateMachine[Door, Ev]:
    return StateMachine(
        "door",
        Door.OPEN,
        [
            Transition(Ev.SHUT, frozenset({Door.OPEN}), Door.CLOSED),
            Transition(Ev.OPEN, frozenset({Door.CLOSED}), Door.OPEN),
            Transition(Ev.LOCK, frozenset({Door.CLOSED, Door.OPEN}), Door.LOCKED),
        ],
    )


def test_target_and_invalid_transition() -> None:
    machine = StateMachine(
        "door", Gate.OPEN, [Transition(Ev.SHUT, frozenset({Gate.OPEN}), Gate.CLOSED)]
    )
    assert machine.target(Ev.SHUT, Gate.OPEN) is Gate.CLOSED
    with pytest.raises(InvalidTransition) as err:
        machine.target(Ev.SHUT, Gate.CLOSED)
    assert (err.value.event, err.value.state, err.value.permitted) == (
        Ev.SHUT,
        Gate.CLOSED,
        frozenset(),
    )
    assert err.value.machine == "door"
    assert (
        str(err.value)
        == "door: event 'shut' is not permitted in state 'closed'; permitted there: none"
    )


def test_invalid_transition_names_the_events_that_are_permitted() -> None:
    with pytest.raises(InvalidTransition, match=r"permitted there: lock, open$") as err:
        door().target(Ev.SHUT, Door.CLOSED)
    assert err.value.permitted == {Ev.OPEN, Ev.LOCK}


def test_one_event_cannot_lead_two_ways_from_one_state() -> None:
    with pytest.raises(
        InvalidMachineDefinition, match="event 'shut' is defined twice from state 'open'"
    ):
        StateMachine(
            "door",
            Door.OPEN,
            [
                Transition(Ev.SHUT, frozenset({Door.OPEN}), Door.CLOSED),
                Transition(Ev.SHUT, frozenset({Door.OPEN, Door.CLOSED}), Door.LOCKED),
            ],
        )


def test_one_event_may_have_rows_from_different_states() -> None:
    machine = StateMachine(
        "door",
        Door.OPEN,
        [
            Transition(Ev.LOCK, frozenset({Door.OPEN}), Door.CLOSED),
            Transition(Ev.LOCK, frozenset({Door.CLOSED}), Door.LOCKED),
        ],
    )
    assert (machine.target(Ev.LOCK, Door.OPEN), machine.target(Ev.LOCK, Door.CLOSED)) == (
        Door.CLOSED,
        Door.LOCKED,
    )
    assert machine.events == (Ev.LOCK,)


def test_permitted_events_final_states_describe_and_mermaid() -> None:
    machine = door()
    assert (machine.name, machine.initial) == ("door", Door.OPEN)
    assert machine.states == (Door.OPEN, Door.CLOSED, Door.LOCKED)
    assert machine.events == (Ev.SHUT, Ev.OPEN, Ev.LOCK)
    assert machine.permitted_events(Door.OPEN) == {Ev.SHUT, Ev.LOCK}
    assert machine.permitted_events(Door.LOCKED) == frozenset()
    assert machine.can_fire(Ev.LOCK, Door.CLOSED)
    assert not machine.can_fire(Ev.OPEN, Door.OPEN)
    assert machine.final_states == {Door.LOCKED}
    assert machine.in_order(frozenset({Door.LOCKED, Door.OPEN})) == (Door.OPEN, Door.LOCKED)
    assert machine.describe() == {
        "name": "door",
        "initial": "open",
        "states": ["open", "closed", "locked"],
        "final_states": ["locked"],
        "events": ["shut", "open", "lock"],
        "transitions": [
            {"event": "shut", "from": ["open"], "to": "closed"},
            {"event": "open", "from": ["closed"], "to": "open"},
            {"event": "lock", "from": ["open", "closed"], "to": "locked"},
        ],
    }
    assert machine.to_mermaid() == (
        "stateDiagram-v2\n"
        "    [*] --> open\n"
        "    open --> closed: shut\n"
        "    closed --> open: open\n"
        "    open --> locked: lock\n"
        "    closed --> locked: lock\n"
        "    locked --> [*]\n"
    )


def test_a_transition_with_no_sources_is_refused() -> None:
    with pytest.raises(InvalidMachineDefinition, match="event 'lock' has no source states"):
        StateMachine(
            "door",
            Gate.OPEN,
            [
                Transition(Ev.SHUT, frozenset({Gate.OPEN}), Gate.CLOSED),
                Transition(Ev.LOCK, frozenset[Gate](), Gate.CLOSED),
            ],
        )


def test_a_state_that_cannot_be_reached_from_the_initial_one_is_refused() -> None:
    with pytest.raises(InvalidMachineDefinition, match=r"not reachable from 'open': locked$"):
        StateMachine(
            "door",
            Door.OPEN,
            [
                Transition(Ev.SHUT, frozenset({Door.OPEN}), Door.CLOSED),
                Transition(Ev.LOCK, frozenset({Door.LOCKED}), Door.OPEN),
            ],
        )


class Loads(Protocol):
    """`pickle.loads`, typed as returning an object to narrow rather than Any."""

    def __call__(self, data: bytes, /) -> object:
        """Rebuild a value from its pickled bytes."""
        ...


UNPICKLE: Loads = pickle.loads


def test_an_invalid_transition_pickles_and_copies_with_its_details() -> None:
    """A stored or copied InvalidTransition keeps the machine, event, state and permitted."""
    with pytest.raises(InvalidTransition) as raised:
        door().target(Ev.SHUT, Door.CLOSED)
    error = raised.value.with_node("send")
    for copied in [UNPICKLE(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)]:
        assert isinstance(copied, InvalidTransition)
        assert copied == error
        assert (copied.machine, copied.event, copied.state, copied.permitted, copied.node) == (
            "door",
            Ev.SHUT,
            Door.CLOSED,
            frozenset({Ev.OPEN, Ev.LOCK}),
            "send",
        )


def test_an_invalid_machine_definition_is_a_permanent_state_machine_error() -> None:
    """It pickles and copies like any error, and no retry could fix a bad table."""
    error = InvalidMachineDefinition("door: event 'lock' has no source states")
    assert (error.type, error.permanent) == ("invalid_machine_definition", True)
    base = StateMachineError("any machine error")
    assert (base.type, base.permanent) == ("state_machine_error", False)
    for original in (error, base):
        for copied in [
            UNPICKLE(pickle.dumps(original)),
            copy.copy(original),
            copy.deepcopy(original),
        ]:
            assert type(copied) is type(original)
            assert copied == original
