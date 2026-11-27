"""Builds the runs module's objects.

The run machine is a plain value and needs no building. The transitioner is built here because
its wiring carries a rule: the history listener always comes first. `RunCreator`, `SubmitRun`,
`ClaimRun`, `HeartbeatRun`, `CompleteSegment`, `DecideApproval`, `CancelRun`, `ReplayRun`,
`RetryDueRuns` and `DueRetriesJob` take only what the caller already holds (the clock, the
listeners, the retry policy, the result cap, and the `admit` and `dispatch` calls from
`modules/dispatch`), so the platform and the apps build them from their constructors.
"""

from collections.abc import Sequence

from core.clock import Clock
from modules.runs.machines.run_machine import RUN_MACHINE
from modules.runs.protocols.state_change_listener_protocol import StateChangeListener
from modules.runs.services.history_listener import HistoryListener
from modules.runs.services.transitioner import Transitioner


def build_transitioner(clock: Clock, listeners: Sequence[StateChangeListener] = ()) -> Transitioner:
    """Build the transitioner on the run machine, with the history listener always first."""
    return Transitioner(RUN_MACHINE, [HistoryListener(), *listeners], clock)
