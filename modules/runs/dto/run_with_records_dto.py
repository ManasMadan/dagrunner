"""A run with every record kept about it."""

from collections.abc import Sequence
from dataclasses import dataclass

from modules.runs.dto.approval_record_dto import ApprovalRecord
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_step_dto import RunStep
from modules.runs.dto.state_change_dto import StateChange


@dataclass(frozen=True, slots=True)
class RunWithRecords:
    """A run, the steps it has taken, the approvals decided on it and its history, oldest first."""

    run: Run
    steps: Sequence[RunStep]
    approvals: Sequence[ApprovalRecord]
    history: Sequence[StateChange]
