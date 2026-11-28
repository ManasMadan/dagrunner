"""The run machine: the eleven states and sixteen events of section 9 of the design.

This table is the whole lifecycle of a run. Adding a state or an event is a new row here and
a regenerated `docs/state-machines.md`; no other code decides where an event leads.
"""

from core.statemachine import StateMachine, Transition
from modules.runs.enums.run_event import RunEvent
from modules.runs.enums.run_state import RunState

_S = RunState
_E = RunEvent


def _row(
    event: RunEvent, sources: set[RunState], target: RunState
) -> Transition[RunState, RunEvent]:
    """Build one transition, so the table below reads like the one in the design."""
    return Transition(event, frozenset(sources), target)


RUN_MACHINE: StateMachine[RunState, RunEvent] = StateMachine(
    "run",
    _S.QUEUED,
    [
        _row(_E.ADMIT, {_S.QUEUED}, _S.READY),
        _row(_E.DISPATCH, {_S.READY}, _S.DISPATCHED),
        _row(_E.CLAIM, {_S.DISPATCHED}, _S.RUNNING),
        _row(_E.HAND_OFF, {_S.RUNNING}, _S.READY),
        _row(_E.PAUSE_FOR_APPROVAL, {_S.RUNNING}, _S.AWAITING_APPROVAL),
        _row(_E.SUCCEED, {_S.RUNNING}, _S.SUCCEEDED),
        _row(_E.SCHEDULE_RETRY, {_S.RUNNING}, _S.RETRY_WAIT),
        _row(_E.FAIL, {_S.RUNNING}, _S.FAILED),
        _row(_E.RELEASE, {_S.RUNNING}, _S.READY),
        _row(_E.REQUEST_CANCEL, {_S.RUNNING}, _S.CANCELLING),
        _row(_E.CONFIRM_CANCEL, {_S.CANCELLING}, _S.CANCELLED),
        _row(_E.RETRY_DUE, {_S.RETRY_WAIT}, _S.READY),
        _row(_E.APPROVE, {_S.AWAITING_APPROVAL}, _S.READY),
        _row(_E.REJECT, {_S.AWAITING_APPROVAL}, _S.REJECTED),
        _row(
            _E.CANCEL,
            {_S.QUEUED, _S.READY, _S.DISPATCHED, _S.RETRY_WAIT, _S.AWAITING_APPROVAL},
            _S.CANCELLED,
        ),
        _row(_E.REPLAY, {_S.FAILED}, _S.QUEUED),
    ],
)
