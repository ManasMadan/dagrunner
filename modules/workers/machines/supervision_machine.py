"""The supervision machine: a worker's handling of one segment's child process (spec section 9).

The child either exits on its own (`child_exited`) or is told to stop for a reason and then
goes (`stop`, `child_stopped`). What gets recorded for the run is the outcome table in
`services/decide_outcome.py`, not a branch on how the segment got to `done`.
"""

from core.statemachine import StateMachine, Transition
from modules.workers.enums.supervision_event import SupervisionEvent
from modules.workers.enums.supervision_state import SupervisionState

_S = SupervisionState
_E = SupervisionEvent

SUPERVISION_MACHINE: StateMachine[SupervisionState, SupervisionEvent] = StateMachine(
    "supervision",
    _S.STARTING,
    [
        Transition(_E.CHILD_STARTED, frozenset({_S.STARTING}), _S.RUNNING),
        Transition(_E.CHILD_EXITED, frozenset({_S.RUNNING}), _S.DONE),
        Transition(_E.STOP, frozenset({_S.RUNNING}), _S.STOPPING),
        Transition(_E.CHILD_STOPPED, frozenset({_S.STOPPING}), _S.DONE),
    ],
)
