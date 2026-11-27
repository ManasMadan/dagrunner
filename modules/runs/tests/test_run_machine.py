import pytest

from core.statemachine import InvalidTransition
from modules.runs import (
    FINISHED_STATES,
    IN_PROGRESS_STATES,
    NODE_SLOT_STATES,
    RUN_MACHINE,
    RunEvent,
    RunState,
)

E = RunEvent
Q, RD, D, R, RW, AA, C, S, F, RJ, CD = RunState  # in the order section 9 lists them

TABLE: list[tuple[RunEvent, set[RunState], RunState]] = [
    (E.ADMIT, {Q}, RD),
    (E.DISPATCH, {RD}, D),
    (E.CLAIM, {D}, R),
    (E.HAND_OFF, {R}, RD),
    (E.PAUSE_FOR_APPROVAL, {R}, AA),
    (E.SUCCEED, {R}, S),
    (E.SCHEDULE_RETRY, {R}, RW),
    (E.FAIL, {R}, F),
    (E.RELEASE, {R}, RD),
    (E.REQUEST_CANCEL, {R}, C),
    (E.CONFIRM_CANCEL, {C}, CD),
    (E.RETRY_DUE, {RW}, RD),
    (E.APPROVE, {AA}, RD),
    (E.REJECT, {AA}, RJ),
    (E.CANCEL, {Q, RD, D, RW, AA}, CD),
    (E.REPLAY, {F}, RD),
]


def test_the_states_and_events_carry_the_names_of_section_9() -> None:
    assert [s.value for s in RunState] == [
        "queued",
        "ready",
        "dispatched",
        "running",
        "retry_wait",
        "awaiting_approval",
        "cancelling",
        "succeeded",
        "failed",
        "rejected",
        "cancelled",
    ]
    assert [e.value for e in RunEvent] == [
        "admit",
        "dispatch",
        "claim",
        "hand_off",
        "pause_for_approval",
        "succeed",
        "schedule_retry",
        "fail",
        "release",
        "request_cancel",
        "confirm_cancel",
        "retry_due",
        "approve",
        "reject",
        "cancel",
        "replay",
    ]


@pytest.mark.parametrize(("event", "sources", "target"), TABLE)
def test_run_machine_matches_the_table(
    event: RunEvent, sources: set[RunState], target: RunState
) -> None:
    for state in RunState:
        if state in sources:
            assert RUN_MACHINE.target(event, state) is target
        else:
            with pytest.raises(InvalidTransition):
                RUN_MACHINE.target(event, state)


def test_the_table_covers_every_event() -> None:
    assert {row[0] for row in TABLE} == set(RunEvent)
    assert RUN_MACHINE.events == tuple(RunEvent)


def test_the_run_machine_starts_queued_and_knows_every_state() -> None:
    assert (RUN_MACHINE.name, RUN_MACHINE.initial, RUN_MACHINE.states) == (
        "run",
        Q,
        tuple(RunState),
    )


def test_final_states() -> None:
    assert RUN_MACHINE.final_states == {S, RJ, CD}


def test_failed_is_finished_but_replayable() -> None:
    assert F in FINISHED_STATES
    assert RUN_MACHINE.permitted_events(F) == {E.REPLAY}


def test_the_state_groups_of_section_9() -> None:
    assert {S, F, RJ, CD} == FINISHED_STATES
    assert {RD, D, R, RW, C} == IN_PROGRESS_STATES
    assert {D, R, C} == NODE_SLOT_STATES


def test_every_run_state_is_reachable_from_queued() -> None:
    reached = {Q}
    frontier = [Q]
    while frontier:
        state = frontier.pop()
        for event in RUN_MACHINE.permitted_events(state):
            target = RUN_MACHINE.target(event, state)
            if target not in reached:
                reached.add(target)
                frontier.append(target)
    assert reached == set(RunState)


def test_the_final_states_are_the_finished_ones_except_failed() -> None:
    assert FINISHED_STATES - {F} == RUN_MACHINE.final_states
