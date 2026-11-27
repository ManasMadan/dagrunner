"""Which of a caller's actions a run allows in a state, read from the run machine (spec 9)."""

from modules.runs.enums.run_action import RunAction
from modules.runs.enums.run_event import RunEvent
from modules.runs.enums.run_state import RunState
from modules.runs.machines.run_machine import RUN_MACHINE

# The events behind each action. Cancel is two events: `request_cancel` on a running run, whose
# worker has to stop it, and `cancel` on any other unfinished run.
_EVENTS: dict[RunAction, tuple[RunEvent, ...]] = {
    RunAction.APPROVE: (RunEvent.APPROVE,),
    RunAction.CANCEL: (RunEvent.CANCEL, RunEvent.REQUEST_CANCEL),
    RunAction.REJECT: (RunEvent.REJECT,),
    RunAction.REPLAY: (RunEvent.REPLAY,),
}


def available_actions(state: RunState) -> list[RunAction]:
    """The actions whose events the run machine permits in `state`, in alphabetical order."""
    return [
        action
        for action, events in _EVENTS.items()
        if any(RUN_MACHINE.can_fire(event, state) for event in events)
    ]
